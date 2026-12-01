"""Build LLM system prompt from BotConfig and live call context."""
from __future__ import annotations

import re

from bot_core.models import BotConfig
from bot_core.session_state import (
    APPOINTMENT_WORKFLOW_RULES,
    format_booking_context,
    is_appointment_booking_bot,
)
from services.voicebot.prompts import get_platform_conversation_defaults


# Locale / name → clear speaking instruction for the model.
_LANG_CODE_SPEAK = {
    "hi": "Hindi",
    "hi-in": "Hindi",
    "en": "English",
    "en-in": "English (Indian)",
    "en-us": "English",
    "te": "Telugu",
    "te-in": "Telugu",
    "ta": "Tamil",
    "ta-in": "Tamil",
    "kn": "Kannada",
    "kn-in": "Kannada",
    "mr": "Marathi",
    "mr-in": "Marathi",
    "gu": "Gujarati",
    "gu-in": "Gujarati",
    "bn": "Bengali",
    "bn-in": "Bengali",
    "ml": "Malayalam",
    "ml-in": "Malayalam",
    "ar": "Arabic",
    "ar-sa": "Arabic",
    "ar-eg": "Arabic",
    "ar-ae": "Arabic",
}


def _detect_locked_language_from_text(text: str) -> str | None:
    """If business/runtime prompt locks a speak language, return human name."""
    t = (text or "").lower()
    if not t:
        return None
    # Explicit "only/always/must" Hindi / English patterns (English prose prompts).
    rules = [
        (r"\b(always|must|only)\b[^\n.]{0,40}\b(respond|reply|speak|answer)\b[^\n.]{0,20}\bhindi\b", "Hindi"),
        (r"\b(respond|reply|speak|answer)\b[^\n.]{0,20}\b(in\s+)?hindi\s+only\b", "Hindi"),
        (r"\balways respond in hindi\b", "Hindi"),
        (r"\bmust always respond in hindi\b", "Hindi"),
        (r"\b(always|must|only)\b[^\n.]{0,40}\b(respond|reply|speak|answer)\b[^\n.]{0,20}\benglish\b", "English"),
        (r"\b(respond|reply|speak|answer)\b[^\n.]{0,20}\b(in\s+)?english\s+only\b", "English"),
        (r"\b(always|must|only)\b[^\n.]{0,40}\b(respond|reply|speak|answer)\b[^\n.]{0,20}\btelugu\b", "Telugu"),
        (r"\b(respond|reply|speak|answer)\b[^\n.]{0,20}\b(in\s+)?telugu\s+only\b", "Telugu"),
        (r"\b(always|must|only)\b[^\n.]{0,40}\b(respond|reply|speak|answer)\b[^\n.]{0,20}\btamil\b", "Tamil"),
        (r"\b(respond|reply|speak|answer)\b[^\n.]{0,20}\b(in\s+)?tamil\s+only\b", "Tamil"),
        (r"\b(always|must|only)\b[^\n.]{0,40}\b(respond|reply|speak|answer)\b[^\n.]{0,20}\bkannada\b", "Kannada"),
        (r"\b(respond|reply|speak|answer)\b[^\n.]{0,20}\b(in\s+)?kannada\s+only\b", "Kannada"),
        (r"\b(always|must|only)\b[^\n.]{0,40}\b(respond|reply|speak|answer)\b[^\n.]{0,20}\bmarathi\b", "Marathi"),
        (r"\b(respond|reply|speak|answer)\b[^\n.]{0,20}\b(in\s+)?marathi\s+only\b", "Marathi"),
        (r"\b(always|must|only)\b[^\n.]{0,40}\b(respond|reply|speak|answer)\b[^\n.]{0,20}\barabic\b", "Arabic"),
        (r"\b(respond|reply|speak|answer)\b[^\n.]{0,20}\b(in\s+)?arabic\s+only\b", "Arabic"),
    ]
    for pattern, name in rules:
        if re.search(pattern, t, flags=re.I):
            return name
    return None


def _language_label_from_code(code: str) -> str | None:
    raw = str(code or "").strip().lower().replace("_", "-")
    if not raw:
        return None
    if raw in _LANG_CODE_SPEAK:
        return _LANG_CODE_SPEAK[raw]
    base = raw.split("-", 1)[0]
    return _LANG_CODE_SPEAK.get(base) or _LANG_CODE_SPEAK.get(raw)


def _language_hint(config: BotConfig, connection) -> str:
    """Strong language section so the model cannot miss business language locks."""
    vs = config.voice_settings or {}
    models = getattr(config, "models", None) or {}
    business = (config.resolved_system_prompt or "") + "\n" + (config.runtime_prompt or "")

    locked = _detect_locked_language_from_text(business)
    preferred_code = (
        vs.get("language")
        or vs.get("tts_language")
        or models.get("language")
        or getattr(connection, "tts_language", None)
        or getattr(connection, "stt_language", None)
        or ""
    )
    preferred_code = str(preferred_code).strip()
    code_label = _language_label_from_code(preferred_code)

    # Business text may explicitly allow matching the caller (multilingual bots).
    allow_match = bool(
        re.search(
            r"\b(match\s+(the\s+)?caller'?s?\s+language|follow\s+(the\s+)?caller'?s?\s+language|"
            r"switch\s+(languages?|with\s+(the\s+)?caller)|multilingual\b)",
            business,
            flags=re.I,
        )
    )

    if locked:
        return (
            f"# LANGUAGE (LOCKED BY BUSINESS PROMPT — HIGHEST PRIORITY)\n"
            f"You MUST speak {locked} on every reply to the caller.\n"
            f"Even if the caller uses English letters, Hinglish, roman script, or mixed words, "
            f"your spoken reply must still be in {locked}.\n"
            f"Never reply in a different language unless the business prompt explicitly allows it.\n"
            f"Brand and product names may stay in English; all other speech stays in {locked}."
        )
    if preferred_code or code_label:
        label = code_label or preferred_code
        if allow_match:
            return (
                f"# LANGUAGE\n"
                f"Preferred language: {label}"
                + (f" (code {preferred_code})." if preferred_code else ".")
                + "\nThe business prompt allows matching the caller: if they clearly use another "
                "language, you may reply in that language; otherwise use the preferred language."
            )
        # Panel bots with te-IN / hi-IN / en-IN should stay consistent every turn.
        return (
            f"# LANGUAGE (CONFIGURED — HIGH PRIORITY)\n"
            f"You MUST speak {label} on every reply to the caller"
            + (f" (config code {preferred_code})." if preferred_code else ".")
            + f"\nEven if STT text is English, romanized, or mixed, reply in {label}.\n"
            f"Only switch language if the BUSINESS PROMPT explicitly allows matching the caller.\n"
            f"Brand and product names may stay in English; all other speech stays in {label}."
        )
    return (
        "# LANGUAGE\n"
        "No fixed language configured. Match the caller's language on each turn. "
        "Stay consistent once a clear language is established."
    )


class PromptBuilder:
    def build_system_messages(self, config: BotConfig, connection, user_query: str) -> list:
        """Assemble system messages for every panel bot.

        Order (production):
        1) Strong platform conversation defaults (all bots)
        2) Language section (business lock wins)
        3) Business / frontend system_prompt (per bot)
        4) Optional runtime / strict / appointment extras
        5) Optional RAG context as separate system message
        """
        parts: list[str] = [
            get_platform_conversation_defaults(),
        ]

        # Business knowledge from frontend/DB — primary product/facts source.
        # Language hint depends on business text, so compute after we know the prompt.
        if config.resolved_system_prompt:
            parts.append(
                "# BUSINESS PROMPT (SOURCE OF TRUTH FOR ROLE, FACTS, AND FLOW)\n"
                + config.resolved_system_prompt.strip()
            )

        # Language after business prompt is still fine: model reads full system message.
        # Insert language as second block for primacy (rebuild order).
        language_block = _language_hint(config, connection)
        parts.insert(1, language_block)
        if config.runtime_prompt:
            parts.append(config.runtime_prompt)
        if config.strict_policy:
            parts.append(config.strict_policy)

        if is_appointment_booking_bot(config):
            booking_ctx = format_booking_context(getattr(connection, "message_log", []) or [])
            if booking_ctx:
                parts.append(booking_ctx)
            parts.append(APPOINTMENT_WORKFLOW_RULES)

        system_content = "\n\n".join(p for p in parts if p and str(p).strip())

        if getattr(connection, "customer_identified", False) and connection.ticket_count is not None:
            ticket_info = (
                f"\n\nCUSTOMER TICKET INFORMATION:\n"
                f"- Customer identified: {connection.customer_name}\n"
                f"- Current ticket count: {connection.ticket_count}\n"
            )
            if connection.ticket_count == 0:
                ticket_info += (
                    "- The caller has no existing tickets. Assist briefly if needed. "
                    "A ticket with the full call transcription will be created automatically when the call ends."
                )
            else:
                ticket_info += "- The caller already has open tickets. Do not create a new ticket."
            system_content += ticket_info

        messages = [{"role": "system", "content": system_content}]

        rag_context = self._fetch_rag(config, connection, user_query)
        if rag_context:
            messages.append(
                {
                    "role": "system",
                    "content": (
                        f"Knowledge Base Context:\n{rag_context}\n\n"
                        "Use this context to answer the user's question. "
                        "If not relevant, ignore it. Do not invent beyond this context and the business prompt."
                    ),
                }
            )
            connection.logger.info(
                f"[{connection.uuid}] RAG context attached ({len(rag_context)} chars) bot_id={config.bot_id}"
            )
        else:
            connection.logger.info(f"[{connection.uuid}] No RAG context for bot_id={config.bot_id}")

        return messages

    def _fetch_rag(self, config: BotConfig, connection, user_query: str) -> str:
        if not config.bot_id:
            return ""
        try:
            from services.rag_service import get_rag_service, is_bot_rag_enabled

            if not is_bot_rag_enabled(
                voice_settings=config.voice_settings or {},
                models=getattr(config, "models", None) or {},
                rag_documents=config.rag_documents or [],
            ):
                connection.logger.info(
                    f"[{connection.uuid}] RAG skipped (disabled) bot_id={config.bot_id}"
                )
                return ""

            return get_rag_service().retrieve_context(str(config.bot_id), user_query) or ""
        except Exception as exc:
            connection.logger.warning(
                f"[{connection.uuid}] RAG lookup failed bot_id={config.bot_id}: {exc}"
            )
            return ""


_prompt_builder: PromptBuilder | None = None


def get_prompt_builder() -> PromptBuilder:
    global _prompt_builder
    if _prompt_builder is None:
        _prompt_builder = PromptBuilder()
    return _prompt_builder
