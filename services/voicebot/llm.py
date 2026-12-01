"""Groq LLM integration and conversation history."""
import asyncio
import json
import re
from typing import Optional, Tuple

from groq import AsyncGroq

from services.rag_service import get_rag_service
from services.voicebot.config import resolve_groq_model
from services.voicebot.generation import _response_generation_is_current
from services.voicebot.intent import OUT_OF_SCOPE_RESPONSE, detect_conversation_ending_intent
from services.voicebot.prompts import (
    get_platform_conversation_defaults,
    get_voice_call_runtime_prompt,
    get_voicebot_system_prompt,
)
from services.voicebot.text import (
    _summarize_text_for_log,
    _tokenize,
    remove_special_characters,
)

def _get_groq_client(connection) -> AsyncGroq:
    # API key only from connection (DB) — no env/config.json fallback.
    groq_api_key = getattr(connection, "groq_api_key", None)
    if not groq_api_key:
        raise ValueError("GROQ_API_KEY not found in DB for this bot/tenant")

    cached_client = getattr(connection, "_groq_client", None)
    cached_key = getattr(connection, "_groq_client_api_key", None)
    if cached_client is None or cached_key != groq_api_key:
        connection._groq_client = AsyncGroq(api_key=groq_api_key)
        connection._groq_client_api_key = groq_api_key
    return connection._groq_client


def _history_limit(connection, bot_config) -> int:
    if not bot_config:
        return 4
    voice_settings = bot_config.voice_settings or {}
    for key in ("llm_history_messages", "llmHistoryMessages", "history_messages"):
        raw = voice_settings.get(key)
        if raw is not None:
            try:
                return max(4, min(int(raw), 40))
            except Exception:
                break
    # Multi-step panel flows (appointment booking) need more context than short turns.
    try:
        from bot_core.session_state import is_appointment_booking_bot

        if is_appointment_booking_bot(bot_config):
            return 20
    except ImportError:
        pass
    # Keep recent context short for lower LLM latency on phone turns.
    return 8


def _history_messages(connection, bot_config):
    limit = _history_limit(connection, bot_config)
    return (connection.message_log or [])[-limit:]


def _build_conversation_history(query: str, connection) -> list:
    bot_config = getattr(connection, "bot_config", None)
    if bot_config:
        try:
            from bot_core.prompt_builder import get_prompt_builder

            conversation_history = get_prompt_builder().build_system_messages(bot_config, connection, query)
        except ImportError:
            bot_config = None

    if not bot_config:
        strict_policy = (
            "STRICT POLICY:\n"
            "- Use ONLY the provided system prompt as knowledge.\n"
            "- If the user asks anything outside that scope or you don't have info, respond exactly:\n"
            f"  \"{OUT_OF_SCOPE_RESPONSE}\"\n"
            "- If the user says yes/yeah/please, respond briefly that you will transfer.\n"
            "- Keep responses polite and concise.\n"
            "- The caller transcript may contain speech-to-text mistakes.\n"
            "- Before answering, infer the most likely intended meaning from the bot scope, recent conversation, and knowledge-base context.\n"
            "- Silently correct obvious ASR mistakes in your reasoning, but do not mention transcription errors unless the request is truly ambiguous.\n"
            "- If the transcript is ambiguous after using the bot scope and KB context, ask one short clarifying question."
        )
        runtime_prompt = get_voice_call_runtime_prompt()
        system_content = (connection.system_prompt or get_voicebot_system_prompt(connection.client_id))
        platform_defaults = get_platform_conversation_defaults()
        system_content = (
            f"{platform_defaults}\n\n{strict_policy}\n\n{runtime_prompt}\n\n"
            f"# BUSINESS PROMPT (SOURCE OF TRUTH FOR FACTS)\n{system_content}"
        )

        if (
            getattr(connection, "ticketing_api_enabled", False)
            and connection.customer_identified
            and connection.ticket_count is not None
        ):
            ticket_info = (
                f"\n\nCUSTOMER TICKET INFORMATION:\n"
                f"- Customer identified: {connection.customer_name}\n"
                f"- Current ticket count: {connection.ticket_count}\n"
            )
            if connection.ticket_count == 0:
                ticket_info += (
                    "- The caller has no existing tickets.\n"
                    "- Ask the customer to briefly describe their issue.\n"
                    "- Store the issue description in session memory; it will be sent as the ticket comment.\n"
                    "- Do not say the ticket is created until the system confirms ticket creation."
                )
            else:
                ticket_info += (
                    "- The caller already has active tickets.\n"
                    "- Direct them to the support portal and end the call.\n"
                    "- Do not create a new ticket or ask for an issue description."
                )
            system_content += ticket_info

        conversation_history = [{"role": "system", "content": system_content}]

        rag_context = ""
        if connection.bot_id:
            try:
                from services.rag_service import is_bot_rag_enabled

                vs = getattr(connection, "voice_settings", None) or {}
                models = {}
                docs = []
                bot_cfg = getattr(connection, "bot_config", None)
                if bot_cfg:
                    vs = bot_cfg.voice_settings or vs
                    models = bot_cfg.models or {}
                    docs = bot_cfg.rag_documents or []
                if is_bot_rag_enabled(voice_settings=vs, models=models, rag_documents=docs):
                    rag_service = get_rag_service()
                    rag_context = rag_service.retrieve_context(str(connection.bot_id), query)
                else:
                    connection.logger.info(
                        f"[{connection.uuid}] RAG skipped (disabled) for bot_id={connection.bot_id}"
                    )
            except Exception as e:
                connection.logger.warning(
                    f"[{connection.uuid}] Failed to retrieve RAG context for bot_id={connection.bot_id}: {e}"
                )
                rag_context = ""

        if rag_context:
            conversation_history.append({
                "role": "system",
                "content": f"Knowledge Base Context:\n{rag_context}\n\nUse this context to answer the user's question. If not relevant, ignore it."
            })
            ctx_len = len(rag_context)
            connection.logger.info(f"[{connection.uuid}] RAG context attached ({ctx_len} chars) for bot_id={connection.bot_id}")
        else:
            connection.logger.info(f"[{connection.uuid}] No RAG context found for bot_id={connection.bot_id}")

    for msg in _history_messages(connection, bot_config):
        conversation_history.append({
            "role": msg["role"],
            "content": msg["content"]
        })

    conversation_history.append({
        "role": "user",
        "content": f"Raw caller transcript (may include STT mistakes): {query}"
    })
    return conversation_history


def _extract_tts_ready_chunks(text: str, final: bool = False, min_words_for_stream: int = 4) -> Tuple[list, str]:
    """Split streaming LLM text only at sentence ends so speech stays fluent."""
    chunks = []
    buffer = re.sub(r"\s+", " ", text or "").lstrip()
    # Prefer full sentences (.,?,!, danda) — avoid mid-phrase cut for natural TTS.
    sent_re = re.compile(r"[.!?…।॥](?=\s|$)")

    while True:
        m = sent_re.search(buffer)
        if m:
            split_at = m.end()
            chunk = buffer[:split_at].strip()
            buffer = buffer[split_at:].lstrip()
            if chunk:
                chunks.append(chunk)
            continue
        if final and buffer.strip():
            chunks.append(buffer.strip())
            buffer = ""
        break

    return chunks, buffer


def _accumulate_tool_call_delta(tool_calls_acc: dict, delta_tool_calls) -> None:
    for item in delta_tool_calls or []:
        index = getattr(item, "index", None)
        if index is None:
            index = item.get("index") if isinstance(item, dict) else 0
        entry = tool_calls_acc.setdefault(
            index,
            {"id": "", "name": "", "arguments": ""},
        )
        item_id = getattr(item, "id", None) or (item.get("id") if isinstance(item, dict) else None)
        if item_id:
            entry["id"] = item_id
        function = getattr(item, "function", None) or (item.get("function") if isinstance(item, dict) else {}) or {}
        name = getattr(function, "name", None) or function.get("name")
        args = getattr(function, "arguments", None) or function.get("arguments")
        if name:
            entry["name"] = (entry.get("name") or "") + str(name)
        if args:
            entry["arguments"] = (entry.get("arguments") or "") + str(args)


def _finalize_tool_calls(tool_calls_acc: dict) -> list:
    calls = []
    for _, payload in sorted(tool_calls_acc.items()):
        name = (payload.get("name") or "").strip()
        if not name:
            continue
        arguments = payload.get("arguments") or "{}"
        try:
            parsed_args = json.loads(arguments) if isinstance(arguments, str) else arguments
        except Exception:
            parsed_args = {}
        calls.append({"name": name, "arguments": parsed_args, "id": payload.get("id")})
    return calls


async def groq_ai_response(
    query: str,
    connection,
    stream_to_tts: bool = False,
    generation_id: Optional[int] = None,
) -> dict:
    """Call Groq AI for conversation handling."""
    query_summary = _summarize_text_for_log(query)
    connection.logger.info(f"[LLM] [{connection.uuid}] Request: {query_summary}")
    
    default_response = {
        "query": query,
        "predicted_intent": "general",
        "intent_explanation": "AI response generated.",
        "action_response": "Sorry, I'm having trouble right now. Could you please repeat that?",
        "callstatus": "continue",
        "status": "Success"
    }
    
    connection.logger.debug(f"[{connection.uuid}] Groq AI called")

    try:
        if not getattr(connection, "groq_api_key", None):
            connection.logger.error(
                f"[{connection.uuid}] GROQ_API_KEY not found in DB for this bot/tenant!"
            )
            default_response["status"] = "ConfigError"
            return default_response

        if generation_id is not None and not _response_generation_is_current(connection, generation_id):
            return {
                **default_response,
                "status": "Superseded",
                "action_response": "",
                "streamed_chunks": 0,
            }

        groq_client = _get_groq_client(connection)
        connection.logger.debug(f"[{connection.uuid}] Groq client ready")

        conversation_history = _build_conversation_history(query, connection)
        
        connection.logger.debug(f"[{connection.uuid}] Calling Groq AI with {len(conversation_history)} messages")

        requested_model = connection.llm_model or "llama-3.1-8b-instant"
        llm_model = resolve_groq_model(requested_model)
        if llm_model != requested_model:
            connection.logger.warning(
                f"[{connection.uuid}] Mapped unsupported Groq model {requested_model!r} -> {llm_model!r}"
            )
        temperature = max(0.0, min(float(connection.llm_temperature), 1.0))
        # Voice turns should stay short — large max tokens add trailing delay after speech.
        max_completion_tokens = max(40, min(int(connection.llm_max_completion_tokens), 160))
        connection.llm_model = llm_model

        groq_tools = []
        bot_config = getattr(connection, "bot_config", None)
        if bot_config and bot_config.groq_tools():
            groq_tools = bot_config.groq_tools()

        request_kwargs = {
            "model": llm_model,
            "messages": conversation_history,
            "temperature": temperature,
            "max_completion_tokens": max_completion_tokens,
            "top_p": 1,
            "stream": True,
            "stop": None,
        }
        connection.logger.info(
            f"[{connection.uuid}] Groq request model={llm_model} max_tokens={max_completion_tokens} "
            f"temp={temperature:.2f} history_msgs={len(conversation_history)} "
            f"stream_to_tts={stream_to_tts}"
        )
        if groq_tools:
            request_kwargs["tools"] = groq_tools
            request_kwargs["tool_choice"] = "auto"

        stream = await groq_client.chat.completions.create(**request_kwargs)

        connection.logger.info(f"[{connection.uuid}] Groq stream opened generation={generation_id}")
        ai_response_parts = []
        tts_buffer = ""
        async_chunks_sent = 0
        tool_calls_acc = {}
        async for chunk in stream:
            if generation_id is not None and not _response_generation_is_current(connection, generation_id):
                connection.logger.info(
                    f"[{connection.uuid}] Groq stream superseded generation={generation_id} "
                    f"reason={connection.active_response_reason}"
                )
                break
            if not connection.conversation_active or connection.pending_hangup:
                connection.logger.info(f"[{connection.uuid}] Groq stream stopping because conversation is ending")
                break
            delta = ""
            delta_tool_calls = None
            try:
                delta_obj = chunk.choices[0].delta
                delta = delta_obj.content or ""
                delta_tool_calls = getattr(delta_obj, "tool_calls", None)
            except Exception:
                delta = ""
            if delta_tool_calls:
                _accumulate_tool_call_delta(tool_calls_acc, delta_tool_calls)
            if not delta:
                continue

            ai_response_parts.append(delta)
            if connection.debug_logger:
                connection.debug_logger.info(
                    f"LLM_EVENT: delta={_summarize_text_for_log(delta)} generation={generation_id}"
                )

            if stream_to_tts:
                tts_buffer += delta
                ready_chunks, tts_buffer = _extract_tts_ready_chunks(
                    tts_buffer,
                    final=False,
                    min_words_for_stream=connection.tts_stream_min_words,
                )
                for ready_chunk in ready_chunks:
                    if generation_id is not None and not _response_generation_is_current(connection, generation_id):
                        break
                    reply_chunk = remove_special_characters(ready_chunk)
                    if not reply_chunk:
                        continue
                    connection.is_streaming = True
                    await connection.tts_queue.put(reply_chunk)
                    async_chunks_sent += 1
                    connection.metrics["tts_chunks_streamed"] += 1
                    connection.logger.info(
                        f"[{connection.uuid}] Streamed chunk queued to TTS "
                        f"generation={generation_id} chunk={async_chunks_sent} "
                        f"text={_summarize_text_for_log(reply_chunk)}"
                    )
                    if connection.debug_logger:
                        connection.debug_logger.info(
                            f"LLM_EVENT: streamed chunk queued generation={generation_id} "
                            f"text={_summarize_text_for_log(reply_chunk)}"
                        )

        ai_response = "".join(ai_response_parts).strip()
        tool_calls = _finalize_tool_calls(tool_calls_acc)

        if tool_calls and bot_config:
            from bot_core.conversation_engine import get_conversation_engine

            tool_message = await get_conversation_engine().execute_llm_tool_calls(
                tool_calls, connection, bot_config
            )
            if tool_message and not ai_response:
                ai_response = tool_message

        if stream_to_tts and _response_generation_is_current(connection, generation_id):
            ready_chunks, _ = _extract_tts_ready_chunks(
                tts_buffer,
                final=True,
                min_words_for_stream=connection.tts_stream_min_words,
            )
            for ready_chunk in ready_chunks:
                if generation_id is not None and not _response_generation_is_current(connection, generation_id):
                    break
                reply_chunk = remove_special_characters(ready_chunk)
                if not reply_chunk:
                    continue
                connection.is_streaming = True
                await connection.tts_queue.put(reply_chunk)
                async_chunks_sent += 1
                connection.metrics["tts_chunks_streamed"] += 1
                connection.logger.info(
                    f"[{connection.uuid}] Final streamed chunk queued to TTS "
                    f"generation={generation_id} chunk={async_chunks_sent} "
                    f"text={_summarize_text_for_log(reply_chunk)}"
                )
                if connection.debug_logger:
                    connection.debug_logger.info(
                        f"LLM_EVENT: final streamed chunk queued generation={generation_id} "
                        f"text={_summarize_text_for_log(reply_chunk)}"
                    )

        if generation_id is not None and not _response_generation_is_current(connection, generation_id):
            return {
                **default_response,
                "status": "Superseded",
                "action_response": "",
                "streamed_chunks": async_chunks_sent,
            }

        connection.logger.info(
            f"[LLM] [{connection.uuid}] Response: {_summarize_text_for_log(ai_response)} "
            f"(generation={generation_id})"
        )
        
        # Enhanced conversation ending detection
        callstatus = "continue"
        
        # Check user query for ending intent using dedicated function
        if detect_conversation_ending_intent(query):
            callstatus = "endconversation"
            connection.logger.info(f"[{connection.uuid}] Conversation ending detected from user query")
        
        # Also check AI response for ending patterns
        ai_response_lower = ai_response.lower()
        ending_ai_patterns = ["goodbye", "bye", "thank you for calling", "have a great day", "take care", "see you later"]
        if any(pattern in ai_response_lower for pattern in ending_ai_patterns):
            callstatus = "endconversation"
            connection.logger.info(f"[{connection.uuid}] Conversation ending detected from AI response")
        
        result = {
            "query": query,
            "predicted_intent": "ai_response",
            "intent_explanation": "Groq AI generated response",
            "action_response": ai_response,
            "callstatus": callstatus,
            "status": "Success",
            "tool_calls": tool_calls,
        }
        if stream_to_tts:
            result["streamed_chunks"] = async_chunks_sent
        connection.metrics["llm_turns"] += 1
        connection.logger.info(
            f"[{connection.uuid}] groq_ai_response returning "
            f"status={result['status']} callstatus={callstatus} streamed_chunks={async_chunks_sent}"
        )
        return result

    except asyncio.CancelledError:
        connection.logger.info(f"[{connection.uuid}] Groq AI request cancelled generation={generation_id}")
        raise
    except Exception as e:
        model_used = getattr(connection, "llm_model", None) or "unknown"
        connection.logger.error(
            f"[{connection.uuid}] Groq AI error model={model_used}: {e}"
        )
        default_response["status"] = "ProviderError"
        return default_response
