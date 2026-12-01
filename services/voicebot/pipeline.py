"""User transcript processing: LLM -> TTS."""
import asyncio

from services.voicebot.call_control import _send_transfer_event
from services.voicebot.intent import (
    OUT_OF_SCOPE_RESPONSE,
    _is_affirmative,
    _is_goodbye_text,
    _is_negative,
    _is_out_of_scope_reply,
    _is_transfer_offer,
    detect_hard_hangup_intent,
    detect_soft_hangup_intent,
    get_hangup_confirm_message,
    get_human_transfer_offer_message,
    get_sales_confirmed_message,
    get_sales_declined_message,
    offer_human_on_out_of_scope,
    sanitize_caller_facing_reply,
)
from services.voicebot.call_trace_log import (
    log_call_trace_llm,
    log_call_trace_stt,
    mark_call_trace_error,
)
from services.voicebot.generation import (
    _response_generation_is_current,
    _start_response_generation,
)
from services.voicebot.llm import groq_ai_response
from services.voicebot.logging import log_interaction
from services.voicebot.prompts import get_goodbye_message
from services.voicebot.text import (
    _finish_transcript_processing,
    _claim_transcript_processing,
    _normalize_transcript_key,
    _summarize_text_for_log,
    remove_special_characters,
)
async def process_transcript(transcript: str, connection, is_partial: bool = False):
    """
    Process the recognized transcript: log it, call Groq AI,
    and if a valid reply is generated, send it via TTS.
    """
    transcript_summary = _summarize_text_for_log(transcript)
    connection.logger.info(
        f"[STT] [{connection.uuid}] Processing transcript partial={is_partial} text={transcript_summary}"
    )
    
    # Only process if conversation is active
    if not connection.conversation_active:
        connection.logger.warning(
            f"[{connection.uuid}] Conversation not active, ignoring transcript={transcript_summary}"
        )
        if connection.debug_logger:
            connection.debug_logger.info(f"LLM_EVENT: transcript ignored - conversation not active")
        return
    
    transcript_key = _claim_transcript_processing(connection, transcript, is_partial=is_partial)
    if not transcript_key:
        normalized = _normalize_transcript_key(transcript)
        if not normalized:
            connection.logger.info(
                f"[{connection.uuid}] Skipping transcript with empty dedupe key={transcript_summary}"
            )
        else:
            connection.logger.info(f"[{connection.uuid}] Skipping duplicate transcript={transcript_summary}")
        if connection.debug_logger:
            connection.debug_logger.info(
                f"LLM_EVENT: duplicate transcript skipped - {transcript_summary}"
            )
        return

    generation_id = None
    try:
        connection.active_response_task = asyncio.current_task()
        generation_id = _start_response_generation(
            connection,
            reason="partial_transcript" if is_partial else "final_transcript",
        )

        # For partial transcripts, don't log to file (only final results)
        if not is_partial:
            connection.awaiting_stt_result = False
            connection.interrupted_tts_message = ""
            connection.user_currently_speaking = False
            log_interaction(connection, "user", transcript)
            log_call_trace_stt(connection, transcript)
        if connection.debug_logger:
            connection.debug_logger.info(
                f"LLM_EVENT: calling Groq AI generation={generation_id} transcript={transcript_summary}"
            )

        # Soft/hard hangup + sales consent (before pre-LLM validation).
        if not is_partial:
            if getattr(connection, "sales_offer_pending", False):
                vs = getattr(connection, "voice_settings", None) or {}
                if getattr(connection, "bot_config", None) and connection.bot_config.voice_settings:
                    vs = connection.bot_config.voice_settings
                if _is_affirmative(transcript):
                    connection.sales_offer_pending = False
                    connection.is_streaming = True
                    await connection.tts_queue.put(get_sales_confirmed_message(vs))
                    return
                if _is_negative(transcript):
                    connection.sales_offer_pending = False
                    connection.is_streaming = True
                    await connection.tts_queue.put(get_sales_declined_message(vs))
                    return

            if getattr(connection, "hangup_offer_pending", False):
                if (
                    _is_affirmative(transcript)
                    or detect_hard_hangup_intent(transcript)
                    or detect_soft_hangup_intent(transcript)
                ):
                    connection.hangup_offer_pending = False
                    goodbye = get_goodbye_message(connection.client_id)
                    connection.conversation_active = False
                    connection.pending_hangup = True
                    connection.is_streaming = True
                    await connection.tts_queue.put(remove_special_characters(goodbye))
                    return
                if _is_negative(transcript):
                    connection.hangup_offer_pending = False
                    connection.is_streaming = True
                    await connection.tts_queue.put("Of course. How else can I help you?")
                    return
            elif detect_hard_hangup_intent(transcript):
                connection.hangup_offer_pending = False
                connection.conversation_active = False
                connection.pending_hangup = True
                connection.is_streaming = True
                await connection.tts_queue.put(
                    remove_special_characters(get_goodbye_message(connection.client_id))
                )
                return
            elif detect_soft_hangup_intent(transcript):
                connection.hangup_offer_pending = True
                vs = getattr(connection, "voice_settings", None) or {}
                if getattr(connection, "bot_config", None) and connection.bot_config.voice_settings:
                    vs = connection.bot_config.voice_settings
                connection.is_streaming = True
                await connection.tts_queue.put(get_hangup_confirm_message(vs))
                return

        bot_config = getattr(connection, "bot_config", None)
        conversation_engine = None
        if bot_config:
            try:
                from bot_core.conversation_engine import get_conversation_engine

                conversation_engine = get_conversation_engine()
            except ImportError:
                conversation_engine = None
        if bot_config and conversation_engine and not is_partial:
            pre_outcome = conversation_engine.pre_llm_validation(transcript, connection, bot_config)
            if pre_outcome and pre_outcome.handled:
                applied = await conversation_engine.apply_outcome(pre_outcome, connection, bot_config)
                if applied.get("handled"):
                    connection.logger.info(
                        f"[{connection.uuid}] Pre-LLM validation handled rule={pre_outcome.rule_name} "
                        f"action={applied.get('action')}"
                    )
                    if applied.get("callstatus") == "endconversation":
                        connection.conversation_active = False
                        connection.pending_hangup = True
                    return

        # If we already offered transfer, handle yes/no before calling LLM.
        if (
            not bot_config
            and connection.transfer_offer_pending
            and not connection.transfer_initiated
            and not is_partial
        ):
            if _is_affirmative(transcript):
                announce = "Sure, I will transfer your call to a human agent now."
                connection.is_streaming = True
                await connection.tts_queue.put(announce)
                await _send_transfer_event(connection, reason="caller_confirmed_transfer")
                connection.transfer_initiated = True
                return
            if _is_negative(transcript):
                connection.transfer_offer_pending = False
                reply = "Okay. Let me know if I can help with anything else."
                connection.is_streaming = True
                await connection.tts_queue.put(reply)
                return
        
        # Keep artificial delay near zero — real latency is LLM+TTS.
        if connection.response_delay_s > 0 and not is_partial:
            await asyncio.sleep(min(connection.response_delay_s, 0.05))

        # Stream LLM tokens to TTS as soon as a phrase is ready (much lower time-to-first-audio).
        # Opt out via voice_settings.enable_llm_stream_tts = false if a bot needs one full synthesis.
        stream_to_tts = True
        voice_settings = {}
        if bot_config:
            voice_settings = bot_config.voice_settings or {}
        elif getattr(connection, "voice_settings", None):
            voice_settings = connection.voice_settings or {}
        stream_pref = (
            voice_settings.get("enable_llm_stream_tts")
            if voice_settings.get("enable_llm_stream_tts") is not None
            else voice_settings.get("enableLlmStreamTts")
        )
        if stream_pref is not None:
            stream_to_tts = str(stream_pref).strip().lower() in {"1", "true", "yes", "y", "on"}
        try:
            ai_response = await groq_ai_response(
                transcript,
                connection,
                stream_to_tts=stream_to_tts,
                generation_id=generation_id,
            )
        except Exception as e:
            connection.logger.error(f"[{connection.uuid}] ERROR in groq_ai_response: {e}")
            mark_call_trace_error(connection, "llm", str(e))
            if connection.debug_logger:
                connection.debug_logger.info(f"LLM_EVENT: ERROR in groq_ai_response: {e}")
            # Return default response
            ai_response = {
                "query": transcript,
                "predicted_intent": "error",
                "intent_explanation": f"Error: {e}",
                "action_response": "I'm sorry, I'm having trouble processing your request right now.",
                "callstatus": "continue",
                "status": "Error"
            }

        if not _response_generation_is_current(connection, generation_id):
            connection.logger.info(
                f"[{connection.uuid}] Discarding superseded response generation={generation_id}"
            )
            return
        
        content = ai_response.get("action_response", "")
        connection.logger.info(
            f"[LLM] [{connection.uuid}] Reply ready: {_summarize_text_for_log(content)} "
            f"(generation={generation_id})"
        )
        
        if content:
            reply = sanitize_caller_facing_reply(remove_special_characters(content))
            streamed_chunks = int(ai_response.get("streamed_chunks") or 0)

            if bot_config and conversation_engine:
                post_outcome = conversation_engine.post_llm_validation(reply, connection, bot_config)
                if post_outcome:
                    if post_outcome.action == "speak" and post_outcome.message:
                        reply = remove_special_characters(post_outcome.message)
                    elif post_outcome.action == "transfer_offer":
                        connection.transfer_offer_pending = True
                        offer_text = post_outcome.message or get_human_transfer_offer_message(
                            (bot_config.voice_settings if bot_config else None) or {}
                        )
                        reply = remove_special_characters(offer_text)
                    elif post_outcome.action == "end_call":
                        ai_response["callstatus"] = "endconversation"
                    elif post_outcome.action == "tool" and post_outcome.tool_name:
                        applied = await conversation_engine.apply_outcome(post_outcome, connection, bot_config)
                        if applied.get("message"):
                            reply = remove_special_characters(applied["message"])
                        if applied.get("callstatus") == "endconversation":
                            ai_response["callstatus"] = "endconversation"
                        if applied.get("handled"):
                            connection.logger.info(
                                f"[{connection.uuid}] Post-LLM validation tool rule={post_outcome.rule_name}"
                            )
            else:
                vs = getattr(connection, "voice_settings", None) or {}
                if _is_out_of_scope_reply(reply) and not _is_transfer_offer(reply):
                    if offer_human_on_out_of_scope(vs):
                        reply = get_human_transfer_offer_message(vs)
                        connection.transfer_offer_pending = True
                    else:
                        reply = (
                            (vs.get("out_of_scope_response") or vs.get("outOfScopeResponse"))
                            or OUT_OF_SCOPE_RESPONSE
                        )
                if _is_transfer_offer(reply):
                    connection.transfer_offer_pending = True

            connection.logger.info(
                f"[{connection.uuid}] Streamed response prepared for TTS "
                f"generation={generation_id} text={_summarize_text_for_log(reply)}"
            )
            if not is_partial:
                log_call_trace_llm(connection, reply)
            if connection.debug_logger:
                connection.debug_logger.info(
                    f"LLM_EVENT: streamed response complete generation={generation_id} "
                    f"content={_summarize_text_for_log(reply)}"
                )

            # Check if conversation should end
            if ai_response.get("callstatus") == "endconversation" and not is_partial:
                connection.logger.info(f"[{connection.uuid}] Conversation ending detected - sending graceful goodbye")
                connection.conversation_active = False
                if connection.debug_logger:
                    connection.debug_logger.info(f"LLM_EVENT: conversation ending")

                if streamed_chunks > 0:
                    # Reply already spoken in streamed chunks; do not queue goodbye again.
                    connection.pending_hangup = True
                    if connection.debug_logger:
                        connection.debug_logger.info(
                            f"LLM_EVENT: hangup pending after streamed end (chunks={streamed_chunks})"
                        )
                elif _is_goodbye_text(reply):
                    connection.pending_hangup = True
                    if connection.debug_logger:
                        connection.debug_logger.info(f"LLM_EVENT: goodbye already spoken; hangup pending")
                else:
                    # Send a final thank you message before ending
                    final_message = get_goodbye_message(connection.client_id)
                    print(f"[{connection.uuid}] Sending final message: {final_message}")
                    connection.logger.info(f"[{connection.uuid}] Sending final message: {final_message}")
                    
                    # Send final message to TTS and set pending hangup flag
                    final_reply = remove_special_characters(final_message)
                    connection.is_streaming = True
                    connection.pending_hangup = True
                    await connection.tts_queue.put(final_reply)
                    connection.logger.info(f"[{connection.uuid}] Final TTS message queued - hangup pending after completion")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"LLM_EVENT: final message queued - hangup pending")
                
                # Note: Hangup will be triggered by TTS worker after completion
            else:
                # If the LLM already streamed chunks to TTS, do not enqueue the full reply again.
                if streamed_chunks <= 0:
                    connection.is_streaming = True
                    await connection.tts_queue.put(reply)
        else:
            connection.logger.warning(f"[{connection.uuid}] No content in AI response")
            if connection.debug_logger:
                connection.debug_logger.info(f"LLM_EVENT: no response generated")
                
    except asyncio.CancelledError:
        connection.logger.info(f"[{connection.uuid}] process_transcript cancelled generation={generation_id}")
        raise
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] CRITICAL ERROR in process_transcript: {e}")
        mark_call_trace_error(connection, "llm", str(e))
        if connection.debug_logger:
            connection.debug_logger.info(f"LLM_EVENT: CRITICAL ERROR in process_transcript: {e}")
    finally:
        if getattr(connection, "active_response_task", None) is asyncio.current_task():
            connection.active_response_task = None
        _finish_transcript_processing(connection, transcript_key, remember_recent=not is_partial)
