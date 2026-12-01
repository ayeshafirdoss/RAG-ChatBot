"""Caller intent detection helpers."""
import re
from typing import Optional


def _is_goodbye_text(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in (
        "goodbye", "bye", "thank you for calling", "have a great day", "take care"
    ))


def _is_affirmative(text: str) -> bool:
    t = (text or "").strip().lower()
    return any(
        phrase in t
        for phrase in (
            "yes", "yeah", "yep", "sure", "please do", "ok", "okay",
            "go ahead", "please transfer", "transfer",
        )
    )


def _is_negative(text: str) -> bool:
    t = (text or "").strip().lower()
    return any(phrase in t for phrase in ("no", "nope", "not now", "don't", "do not", "later"))


def _is_issue_description(text: str) -> bool:
    if not text:
        return False
    cleaned = text.strip()
    if len(cleaned) < 15:
        return False
    lower = cleaned.lower()
    if any(greet in lower for greet in ("hello", "hi", "hey", "good morning", "good afternoon", "good evening")):
        return False
    if any(phrase in lower for phrase in ("thank you", "thanks", "yes", "yeah", "no", "nope", "okay", "ok", "sure", "i'm fine", "i am fine")):
        return False
    return True


OUT_OF_SCOPE_RESPONSE = "I don't have information about it."

DEFAULT_SALES_CONSENT_MESSAGE = (
    "For pricing and more details, I can share your contact details with our sales team. "
    "They will get in touch with you shortly. Is that okay?"
)
DEFAULT_SALES_CONFIRMED_MESSAGE = (
    "Thank you. I will share your details with our sales team, "
    "and they will get in touch with you shortly."
)
DEFAULT_SALES_DECLINED_MESSAGE = (
    "No problem. I will not share your details. How else can I help you?"
)
DEFAULT_HUMAN_TRANSFER_OFFER_MESSAGE = (
    "I may not have the details you need. "
    "Would you like me to transfer this call to a live agent?"
)
DEFAULT_HANGUP_CONFIRM_MESSAGE = (
    "Alright. Is there anything else I can help you with, or shall I end the call?"
)
DEFAULT_MAX_CALL_DURATION_MESSAGE = (
    "We've reached the maximum call time. Thank you for calling. Goodbye."
)


def resolve_voice_setting(voice_settings: Optional[dict], *keys: str, default: str = "") -> str:
    vs = voice_settings or {}
    for key in keys:
        val = vs.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return default


def get_sales_consent_message(voice_settings: Optional[dict] = None) -> str:
    return resolve_voice_setting(
        voice_settings, "sales_consent_message", "salesConsentMessage",
        default=DEFAULT_SALES_CONSENT_MESSAGE,
    )


def get_sales_confirmed_message(voice_settings: Optional[dict] = None) -> str:
    return resolve_voice_setting(
        voice_settings, "sales_confirmed_message", "salesConfirmedMessage",
        default=DEFAULT_SALES_CONFIRMED_MESSAGE,
    )


def get_sales_declined_message(voice_settings: Optional[dict] = None) -> str:
    return resolve_voice_setting(
        voice_settings, "sales_declined_message", "salesDeclinedMessage",
        default=DEFAULT_SALES_DECLINED_MESSAGE,
    )


def _truthy_setting(voice_settings: Optional[dict], *keys: str) -> bool:
    vs = voice_settings or {}
    for key in keys:
        val = vs.get(key)
        if val is None:
            continue
        if isinstance(val, bool):
            return val
        if str(val).strip().lower() in {"1", "true", "yes", "y", "on"}:
            return True
    return False


def offer_human_on_out_of_scope(voice_settings: Optional[dict] = None) -> bool:
    return _truthy_setting(voice_settings, "offer_human_on_out_of_scope", "offerHumanOnOutOfScope")


def get_human_transfer_offer_message(voice_settings: Optional[dict] = None) -> str:
    return resolve_voice_setting(
        voice_settings, "human_transfer_offer_message", "humanTransferOfferMessage",
        default=DEFAULT_HUMAN_TRANSFER_OFFER_MESSAGE,
    )


def get_hangup_confirm_message(voice_settings: Optional[dict] = None) -> str:
    return resolve_voice_setting(
        voice_settings, "hangup_confirm_message", "hangupConfirmMessage",
        default=DEFAULT_HANGUP_CONFIRM_MESSAGE,
    )


def get_max_call_duration_seconds(voice_settings: Optional[dict] = None) -> int:
    vs = voice_settings or {}
    raw = (
        vs.get("max_call_duration_seconds")
        or vs.get("maxCallDurationSeconds")
        or vs.get("max_call_duration")
        or 0
    )
    try:
        return max(0, int(float(raw)))
    except (TypeError, ValueError):
        return 0


def get_max_call_duration_message(voice_settings: Optional[dict] = None) -> str:
    return resolve_voice_setting(
        voice_settings, "max_call_duration_message", "maxCallDurationMessage",
        default=DEFAULT_MAX_CALL_DURATION_MESSAGE,
    )


def _is_third_person_narration(text: str) -> bool:
    """True when text is internal staff-style narration, not speech to the caller."""
    t = (text or "").strip().lower()
    if not t:
        return False
    if t.startswith(
        (
            "the caller",
            "the customer",
            "the user",
            "caller ",
            "customer ",
            "user ",
            "caller asked",
            "customer asked",
            "user asked",
        )
    ):
        return True
    return bool(
        re.search(
            r"\b(the\s+)?(caller|customer|user)\s+(is|was|asked|wants|needed|needs|requested|inquiring|wants to|needs to)\b",
            t,
        )
    )


def sanitize_caller_facing_reply(text: str, fallback: Optional[str] = None) -> str:
    reply = (text or "").strip()
    if not reply:
        return (fallback or OUT_OF_SCOPE_RESPONSE).strip()
    if _is_third_person_narration(reply):
        helpful = "I can help with our products and services. What would you like to know?"
        return (fallback or helpful).strip()
    return reply


def _is_out_of_scope_reply(text: str) -> bool:
    t = (text or "").lower()
    return (
        "i don't have information" in t
        or "i dont have information" in t
        or "i don't have info" in t
        or "out of scope" in t
    )


def _is_transfer_offer(text: str) -> bool:
    t = (text or "").lower()
    return ("transfer" in t and "human" in t and "agent" in t) or "transfer the call" in t


def detect_hard_hangup_intent(query: str) -> bool:
    query_lower = (query or "").lower().strip()
    if not query_lower:
        return False
    hard_keywords = (
        "goodbye", "good bye", "bye bye", "bye",
        "hang up", "hangup", "disconnect", "end the call", "end this call",
        "cut the call", "close the call", "okay bye", "ok bye",
        "talk to you later", "see you later", "see you",
    )
    for keyword in hard_keywords:
        if keyword in query_lower:
            return True
    for pattern in (r"\b(please\s+)?(end|disconnect|hang\s*up)\b", r"\b(gotta|got to|have to)\s+go\b"):
        if re.search(pattern, query_lower):
            return True
    return False


def detect_soft_hangup_intent(query: str) -> bool:
    query_lower = (query or "").lower().strip()
    if not query_lower:
        return False
    soft_keywords = (
        "that's all", "thats all", "that's it", "thats it",
        "nothing else", "no more questions", "that's everything", "thats everything",
        "nothing more", "all set", "i'm done", "im done", "i'm finished", "im finished",
        "i am done", "i am finished", "no more",
    )
    for keyword in soft_keywords:
        if keyword in query_lower:
            return True
    for pattern in (
        r"\b(that's|that is|thats)\s+(all|it|everything)\b",
        r"\bno\s+more\b",
        r"\bi'?m?\s+(done|finished|good|all set)\b",
        r"\bappreciate\s+(it|the help)\b",
    ):
        if re.search(pattern, query_lower):
            return True
    return False


def detect_conversation_ending_intent(query: str) -> bool:
    return detect_hard_hangup_intent(query) or detect_soft_hangup_intent(query)
