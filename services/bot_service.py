# import json
# import os
# import random
# import re
# import shutil
# import uuid
# from datetime import timedelta
# from datetime import datetime
# from pathlib import Path
# from typing import Dict, List, Optional

# from livekit.api.access_token import AccessToken, VideoGrants
# from livekit.protocol import agent_dispatch
# from livekit.protocol import room as room_proto

# from repositories.bot_repository import BotRepository
# from services.rag_service import get_rag_service
# from utils.config import get_livekit_api_key, get_livekit_api_secret, get_livekit_ws_url

# BASE_DIR = Path(__file__).resolve().parents[1]
# PROMPT_TEMPLATES_DIR = BASE_DIR / 'convoxccs_prompt_templates'
# PROMPT_TEMPLATES_DIR.mkdir(exist_ok=True)
# RAG_DOCUMENTS_DIR = PROMPT_TEMPLATES_DIR / 'RAG-Document'
# RAG_DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)

# PROVIDER_MODELS = {
#     'openai': {
#         'llm': ['gpt-4o-mini', 'gpt-4'],
#         'stt': ['whisper-1', 'whisper-2'],
#         'tts': ['eleven_multilingual_v2', 'voice-2'],
#         'voice': ['female_1', 'male_2'],
#         'language': ['en-US', 'hi-IN'],
#     },
#     'anthropic': {
#         'llm': ['claude-3.5', 'claude-3'],
#         'stt': ['serenade'],
#         'tts': ['anthropic-tts'],
#         'voice': ['v1', 'v2'],
#         'language': ['en-US'],
#     },
#     'vertex': {
#         'llm': ['gemini-pro', 'gemini-1.5'],
#         'stt': ['vertex-stt'],
#         'tts': ['vertex-tts'],
#         'voice': ['standard'],
#         'language': ['en-US', 'es-ES'],
#     },
# }

# PROVIDER_DEFAULT_KEY_ENVS = {
#     "llm": {
#         "groq": "GROQ_API_KEY",
#         "openai": "OPENAI_API_KEY",
#         "anthropic": "ANTHROPIC_API_KEY",
#         "azure": "AZURE_OPENAI_API_KEY",
#     },
#     "stt": {
#         "groq whisper": "GROQ_API_KEY",
#         "groq": "GROQ_API_KEY",
#         "openai": "OPENAI_API_KEY",
#         "azure": "AZURE_SPEECH_KEY",
#         "deepgram": "DEEPGRAM_API_KEY",
#         "assemblyai": "ASSEMBLYAI_API_KEY",
#     },
#     "tts": {
#         "azure tts": "AZURE_SPEECH_KEY",
#         "azure": "AZURE_SPEECH_KEY",
#         "elevenlabs": "ELEVENLABS_API_KEY",
#         "eleven": "ELEVEN_API_KEY",
#         "playht": "PLAYHT_API_KEY",
#         "google": "GOOGLE_API_KEY",
#     },
# }

# PROVIDER_DEFAULT_BASE_URL = {
#     "groq": "https://api.groq.com/openai/v1",
#     "openai": "https://api.openai.com/v1",
# }


# def _now_iso() -> str:
#     return datetime.utcnow().isoformat() + 'Z'

# def _sanitize_filename(filename: str) -> str:
#     base = os.path.basename(filename or '').strip()
#     if not base:
#         base = 'document'
#     return re.sub(r'[^A-Za-z0-9._-]', '_', base)


# def _unique_filename(filename: str) -> str:
#     safe = _sanitize_filename(filename)
#     stem, ext = os.path.splitext(safe)
#     return f"{stem}-{uuid.uuid4().hex}{ext}"


# class BotService:
#     def __init__(self):
#         self._repo = BotRepository()

#     def _normalize_provider(self, provider: Optional[str], fallback: str) -> str:
#         value = (provider or "").strip().lower()
#         return value or fallback

#     def _resolve_api_key_env(self, kind: str, provider: str, models: Dict) -> Optional[str]:
#         """
#         Return an env var name (not the secret) to be resolved server-side by the voice agent.
#         This prevents leaking raw API keys into LiveKit JWTs/metadata.
#         """
#         env_key_name = (
#             models.get(f"{kind}_api_key_env")
#             or models.get(f"{kind}ApiKeyEnv")
#             or models.get(f"{kind}_provider_api_key_env")
#         )
#         if env_key_name:
#             value = str(env_key_name).strip()
#             return value or None

#         provider_key_name = PROVIDER_DEFAULT_KEY_ENVS.get(kind, {}).get(provider, "")
#         return provider_key_name or None

#     def _build_voice_runtime_configs(self, bot: Dict) -> Dict:
#         models = bot.get("models") or {}

#         llm_provider = self._normalize_provider(models.get("llm_provider") or bot.get("provider"), "groq")
#         llm_model = models.get("llm") or "llama-3.1-8b-instant"
#         llm_api_key_env = self._resolve_api_key_env("llm", llm_provider, models)
#         llm_base_url = models.get("llm_base_url") or PROVIDER_DEFAULT_BASE_URL.get(llm_provider)
#         llm_config = {
#             "provider": llm_provider,
#             "model": llm_model,
#         }
#         if llm_api_key_env:
#             llm_config["api_key_env"] = llm_api_key_env
#         if llm_base_url:
#             llm_config["base_url"] = llm_base_url

#         stt_provider = self._normalize_provider(models.get("stt_provider"), "groq")
#         stt_model = models.get("stt") or "whisper-large-v3"
#         stt_api_key_env = self._resolve_api_key_env("stt", stt_provider, models)
#         stt_base_url = models.get("stt_base_url") or PROVIDER_DEFAULT_BASE_URL.get(stt_provider)
#         stt_config = {
#             "provider": stt_provider,
#             "model": stt_model,
#             "language": models.get("language"),
#         }
#         if stt_api_key_env:
#             stt_config["api_key_env"] = stt_api_key_env
#         if stt_base_url:
#             stt_config["base_url"] = stt_base_url
#         if stt_provider == "azure":
#             stt_config["speech_key_env"] = "AZURE_SPEECH_KEY"
#             stt_config["speech_region_env"] = "AZURE_SPEECH_REGION"

#         tts_provider = self._normalize_provider(models.get("tts_provider"), "azure")
#         tts_voice = models.get("tts") or models.get("voice") or "en-IN-RehaanNeural"
#         tts_api_key_env = self._resolve_api_key_env("tts", tts_provider, models)
#         tts_config = {
#             "provider": tts_provider,
#             "voice": tts_voice,
#         }
#         if tts_api_key_env:
#             tts_config["api_key_env"] = tts_api_key_env
#         if tts_provider in {"azure", "azure tts"}:
#             tts_config["speech_key_env"] = "AZURE_SPEECH_KEY"
#             tts_config["speech_region_env"] = "AZURE_SPEECH_REGION"

#         return {
#             "llm": llm_config,
#             "stt": stt_config,
#             "tts": tts_config,
#         }

#     def _write_prompt_file(self, bot_data: Dict) -> str:
#         provider = bot_data.get('provider') or 'openai'
#         prompt_id = bot_data.get('prompt_id') or str(uuid.uuid4())

#         provider_dir = PROMPT_TEMPLATES_DIR / provider
#         provider_dir.mkdir(parents=True, exist_ok=True)
#         prompt_path = provider_dir / f"{prompt_id}.json"
#         payload = {
#             'prompt_id': prompt_id,
#             'bot_id': bot_data.get('bot_id'),
#             'bot_name': bot_data.get('bot_name'),
#             'campaign_id': bot_data.get('campaign_id'),
#             'provider': provider,
#             'models': bot_data.get('models') or {},
#             'voice_settings': bot_data.get('voice_settings') or {},
#             'system_prompt': bot_data.get('system_prompt'),
#             'rag_documents': bot_data.get('rag_documents') or [],
#             'temperature': bot_data.get('temperature', 0.7),
#             'max_tokens': bot_data.get('max_tokens', 1000),
#             'status': bot_data.get('status', 'draft'),
#             'credits': bot_data.get('credits') or {},
#             'created_at': bot_data.get('created_at') or _now_iso(),
#             'updated_at': _now_iso(),
#         }
#         prompt_path.write_text(json.dumps(payload, indent=2), encoding='utf-8')
#         return str(prompt_path)

#     def create_bot(self, payload: Dict) -> Dict:
#         prompt_id = str(uuid.uuid4())
#         models = payload.get('models') or {}
#         voice_settings = payload.get('voice_settings') or {}
#         create_payload = {
#             'prompt_id': prompt_id,
#             'bot_name': payload.get('bot_name') or f"bot-{prompt_id[:8]}",
#             'campaign_id': payload.get('campaign_id'),
#             'provider': payload.get('provider', 'openai'),
#             'models': models,
#             'voice_settings': voice_settings,
#             'system_prompt': payload.get('system_prompt', ''),
#             'rag_documents': payload.get('rag_documents', []),
#             'temperature': payload.get('temperature', 0.7),
#             'max_tokens': payload.get('max_tokens', 1000),
#             'status': payload.get('status', 'draft'),
#             'credits': payload.get('credits') or {},
#             'prompt_file': None,
#         }

#         bot = self._repo.create_bot(create_payload)
#         if not bot:
#             raise ValueError('Failed to create bot')

#         prompt_file = self._write_prompt_file(bot)
#         updated = self._repo.update_bot(bot['bot_id'], {'prompt_file': prompt_file})
#         return updated or bot

#     def list_bots(self, campaign_id: Optional[str] = None, provider: Optional[str] = None) -> List[Dict]:
#         return self._repo.list_bots(campaign_id=campaign_id, provider=provider)

#     def get_bot(self, bot_id: int) -> Optional[Dict]:
#         return self._repo.get_bot(bot_id)

#     def update_bot(self, bot_id: int, payload: Dict) -> Optional[Dict]:
#         bot = self._repo.update_bot(bot_id, payload)
#         if not bot:
#             return None

#         prompt_file = self._write_prompt_file(bot)
#         refreshed = self._repo.update_bot(bot_id, {'prompt_file': prompt_file})
#         return refreshed or bot

#     def delete_bot(self, bot_id: int) -> bool:
#         return self._repo.delete_bot(bot_id)

#     def upload_documents(self, bot_id: int, documents: List) -> Optional[Dict]:
#         saved_documents: List[Dict[str, str]] = []
#         for upload in documents:
#             original_name = getattr(upload, 'filename', '') or ''
#             unique_name = _unique_filename(original_name)
#             destination = RAG_DOCUMENTS_DIR / unique_name
#             with destination.open('wb') as out_file:
#                 shutil.copyfileobj(upload.file, out_file)
#             saved_documents.append({
#                 'original': original_name,
#                 'stored': unique_name,
#             })

#         bot = self._repo.upload_documents(bot_id, saved_documents)
#         if not bot:
#             return None

#         if saved_documents:
#             bot = self._repo.update_bot(bot_id, {'prompt_id': saved_documents[-1].get('stored')}) or bot

#         rag_service = get_rag_service()
#         for doc in saved_documents:
#             try:
#                 rag_service.index_file(
#                     bot_id=str(bot_id),
#                     stored_name=doc.get('stored', ''),
#                     original_name=doc.get('original', ''),
#                     path=RAG_DOCUMENTS_DIR / doc.get('stored', ''),
#                 )
#             except Exception as e:
#                 try:
#                     logger.error(f"RAG index failed for bot_id={bot_id}, file={doc.get('stored')}: {e}")
#                 except Exception:
#                     pass

#         prompt_file = self._write_prompt_file(bot)
#         refreshed = self._repo.update_bot(bot_id, {'prompt_file': prompt_file})
#         return refreshed or bot

#     def remove_documents(self, bot_id: int, documents: List[str]) -> Optional[Dict]:
#         bot = self._repo.get_bot(bot_id)
#         if not bot:
#             return None

#         def doc_key(item: Dict) -> str:
#             if isinstance(item, dict):
#                 return str(item.get("stored") or item.get("name") or item.get("original") or "")
#             return str(item or "")

#         to_remove = {str(name) for name in (documents or []) if str(name)}
#         existing = bot.get("rag_documents") or []
#         kept = [item for item in existing if doc_key(item) not in to_remove]

#         rag_service = get_rag_service()
#         for name in to_remove:
#             target = RAG_DOCUMENTS_DIR / name
#             if target.exists():
#                 try:
#                     target.unlink()
#                 except Exception:
#                     pass
#             try:
#                 rag_service.remove_document(str(bot_id), name)
#             except Exception:
#                 pass

#         bot = self._repo.update_bot(bot_id, {"rag_documents": kept})
#         if not bot:
#             return None

#         last_stored = None
#         for item in reversed(kept):
#             last_stored = doc_key(item)
#             if last_stored:
#                 break

#         if last_stored:
#             bot = self._repo.update_bot(bot_id, {"prompt_id": last_stored}) or bot
#         prompt_file = self._write_prompt_file(bot)
#         refreshed = self._repo.update_bot(bot_id, {"prompt_file": prompt_file})
#         return refreshed or bot

#     def reindex_documents(self, bot_id: int) -> Optional[Dict]:
#         bot = self._repo.get_bot(bot_id)
#         if not bot:
#             return None
#         rag_service = get_rag_service()
#         docs = bot.get("rag_documents") or []
#         for doc in docs:
#             if isinstance(doc, dict):
#                 stored = doc.get("stored") or doc.get("name") or ""
#                 original = doc.get("original") or doc.get("name") or stored
#             else:
#                 stored = str(doc)
#                 original = str(doc)
#             if not stored:
#                 continue
#             try:
#                 rag_service.index_file(
#                     bot_id=str(bot_id),
#                     stored_name=stored,
#                     original_name=original,
#                     path=RAG_DOCUMENTS_DIR / stored,
#                 )
#             except Exception as e:
#                 try:
#                     logger.error(f"RAG reindex failed for bot_id={bot_id}, file={stored}: {e}")
#                 except Exception:
#                     pass
#         return bot

#     def get_provider_models(self, provider_name: str) -> Dict[str, List[str]]:
#         return PROVIDER_MODELS.get(provider_name, PROVIDER_MODELS['openai'])

#     def get_bot_usage(self, bot_id: int) -> Optional[Dict]:
#         bot = self._repo.get_bot(bot_id)
#         if not bot:
#             return None

#         credits = bot.get('credits') or {}
#         llm_limit = float(credits.get('llm_credit_limit') or 0)
#         llm_used = float(credits.get('llm_credit_used') or 0)
#         stt_limit = float(credits.get('stt_credit_limit') or 0)
#         stt_used = float(credits.get('stt_credit_used') or 0)
#         tts_limit = float(credits.get('tts_credit_limit') or 0)
#         tts_used = float(credits.get('tts_credit_used') or 0)

#         def pct(used: float, limit: float) -> float:
#             if limit <= 0:
#                 return 0.0
#             return min((used / limit) * 100, 100.0)

#         usage = {
#             'bot_id': bot_id,
#             'llm': {'used': llm_used, 'limit': llm_limit, 'percent': pct(llm_used, llm_limit)},
#             'stt': {'used': stt_used, 'limit': stt_limit, 'percent': pct(stt_used, stt_limit)},
#             'tts': {'used': tts_used, 'limit': tts_limit, 'percent': pct(tts_used, tts_limit)},
#         }
#         usage['limit_exceeded'] = any(
#             item['percent'] >= 100.0 for item in (usage['llm'], usage['stt'], usage['tts'])
#         )
#         return usage

#     def test_bot(self, bot_id: int, message: str, session_id: Optional[str] = None) -> Optional[Dict]:
#         bot = self._repo.get_bot(bot_id)
#         if not bot:
#             return None

#         text = (message or "").strip()
#         if not text:
#             return {
#                 "session_id": session_id or str(uuid.uuid4()),
#                 "bot_id": bot_id,
#                 "response": "Please enter a message to test the bot.",
#                 "metrics": {"latency_ms": 0, "tokens": 0},
#             }

#         bot_name = bot.get("bot_name") or "Bot"
#         response = f"[{bot_name}] I received: {text}"
#         if bot.get("system_prompt"):
#             response = f"{response}. Following configured prompt behavior."

#         return {
#             "session_id": session_id or str(uuid.uuid4()),
#             "bot_id": bot_id,
#             "response": response,
#             "metrics": {
#                 "latency_ms": random.randint(120, 620),
#                 "tokens": random.randint(20, 180),
#             },
#         }

#     def create_voice_test_session(self, bot_id: int) -> Optional[Dict]:
#         bot = self._repo.get_bot(bot_id)
#         if not bot:
#             return None

#         room_name = f"bot-test-{bot_id}-{uuid.uuid4().hex[:8]}"
#         identity = f"admin-tester-{uuid.uuid4().hex[:8]}"
#         runtime_configs = self._build_voice_runtime_configs(bot)
#         ttl = timedelta(minutes=20)
#         voice_test_agent_name = os.environ.get("VOICE_TEST_AGENT_NAME", "voice-test-agent").strip() or "voice-test-agent"

#         room_metadata = {
#             "mode": "voice-test",
#             "bot_id": str(bot_id),
#             "template_id": str(bot.get("prompt_id") or ""),
#             "stt_config": runtime_configs["stt"],
#             "llm_config": runtime_configs["llm"],
#             "tts_config": runtime_configs["tts"],
#         }

#         dispatch = agent_dispatch.RoomAgentDispatch(
#             agent_name=voice_test_agent_name,
#             metadata=json.dumps({"mode": "voice-test", "bot_id": str(bot_id)}),
#         )
#         room_config = room_proto.RoomConfiguration(
#             name=room_name,
#             metadata=json.dumps(room_metadata),
#             agents=[dispatch],
#         )

#         token = (
#             AccessToken(
#                 api_key=get_livekit_api_key(),
#                 api_secret=get_livekit_api_secret(),
#             )
#             .with_identity(identity)
#             .with_name(bot.get("bot_name") or f"bot-{bot_id}")
#             .with_ttl(ttl)
#             .with_attributes(
#                 {
#                     "bot_id": str(bot_id),
#                     "mode": "voice-test",
#                 }
#             )
#             .with_room_config(room_config)
#             .with_grants(
#                 VideoGrants(
#                     room_join=True,
#                     room=room_name,
#                     can_publish=True,
#                     can_subscribe=True,
#                 )
#             )
#         )

#         return {
#             "bot_id": bot_id,
#             "bot_name": bot.get("bot_name"),
#             "room_name": room_name,
#             "identity": identity,
#             "ws_url": get_livekit_ws_url(),
#             "token": token.to_jwt(),
#             "expires_at": (datetime.utcnow() + ttl).isoformat() + "Z",
#             "configs": {
#                 "llm": {
#                     "provider": runtime_configs["llm"].get("provider"),
#                     "model": runtime_configs["llm"].get("model"),
#                 },
#                 "stt": {
#                     "provider": runtime_configs["stt"].get("provider"),
#                     "model": runtime_configs["stt"].get("model"),
#                 },
#                 "tts": {
#                     "provider": runtime_configs["tts"].get("provider"),
#                     "voice": runtime_configs["tts"].get("voice"),
#                 },
#             },
#         }


# _bot_service: Optional[BotService] = None


# def get_bot_service() -> BotService:
#     global _bot_service
#     if _bot_service is None:
#         _bot_service = BotService()
#     return _bot_service
import hashlib
import json
import os
import random
import re
import shutil
import uuid
from datetime import timedelta
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from livekit.api.access_token import AccessToken, VideoGrants
from livekit.protocol import agent_dispatch
from livekit.protocol import room as room_proto

from repositories.bot_repository import BotRepository
from services.rag_service import get_rag_service
from utils.config import get_livekit_api_key, get_livekit_api_secret, get_livekit_ws_url
import logging
logger = logging.getLogger(__name__)



BASE_DIR = Path(__file__).resolve().parents[1]
PROMPT_TEMPLATES_DIR = BASE_DIR / 'convoxccs_prompt_templates'
PROMPT_TEMPLATES_DIR.mkdir(exist_ok=True)
RAG_DOCUMENTS_DIR = PROMPT_TEMPLATES_DIR / 'RAG-Document'
RAG_DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)
_WEBSITE_SYNCING: set[str] = set()


def _refresh_hours(value: int) -> int:
    try:
        hours = int(value)
    except (TypeError, ValueError):
        hours = 24
    return min(168, max(1, hours))


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _iso_after_hours(start: str, hours: int) -> str:
    try:
        parsed = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
    except ValueError:
        parsed = datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (parsed + timedelta(hours=_refresh_hours(hours))).replace(microsecond=0).isoformat()


def _source_due(source: Dict, now: datetime) -> bool:
    raw = source.get("next_sync_at")
    if not raw:
        return source.get("status") in {None, "", "pending", "error"}
    try:
        due = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return True
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    return due <= now

PROVIDER_MODELS = {
    'openai': {
        'llm': ['gpt-4o-mini', 'gpt-4'],
        'stt': ['whisper-1', 'whisper-2'],
        'tts': ['eleven_multilingual_v2', 'voice-2'],
        'voice': ['female_1', 'male_2'],
        'language': ['en-US', 'hi-IN'],
    },
    'anthropic': {
        'llm': ['claude-3.5', 'claude-3'],
        'stt': ['serenade'],
        'tts': ['anthropic-tts'],
        'voice': ['v1', 'v2'],
        'language': ['en-US'],
    },
    'vertex': {
        'llm': ['gemini-pro', 'gemini-1.5'],
        'stt': ['vertex-stt'],
        'tts': ['vertex-tts'],
        'voice': ['standard'],
        'language': ['en-US', 'es-ES'],
    },
}

PROVIDER_DEFAULT_KEY_ENVS = {
    "llm": {
        "groq": "GROQ_API_KEY",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "azure": "AZURE_OPENAI_API_KEY",
    },
    "stt": {
        "groq whisper": "GROQ_API_KEY",
        "groq": "GROQ_API_KEY",
        "openai": "OPENAI_API_KEY",
        "azure": "AZURE_SPEECH_KEY",
        "deepgram": "DEEPGRAM_API_KEY",
        "assemblyai": "ASSEMBLYAI_API_KEY",
    },
    "tts": {
        "azure tts": "AZURE_SPEECH_KEY",
        "azure": "AZURE_SPEECH_KEY",
        "elevenlabs": "ELEVENLABS_API_KEY",
        "eleven": "ELEVEN_API_KEY",
        "playht": "PLAYHT_API_KEY",
        "google": "GOOGLE_API_KEY",
    },
}

PROVIDER_DEFAULT_BASE_URL = {
    "groq": "https://api.groq.com/openai/v1",
    "openai": "https://api.openai.com/v1",
}


def _now_iso() -> str:
    return datetime.utcnow().isoformat() + 'Z'

def _sanitize_filename(filename: str) -> str:
    base = os.path.basename(filename or '').strip()
    if not base:
        base = 'document'
    return re.sub(r'[^A-Za-z0-9._-]', '_', base)


def _unique_filename(filename: str) -> str:
    safe = _sanitize_filename(filename)
    stem, ext = os.path.splitext(safe)
    return f"{stem}-{uuid.uuid4().hex}{ext}"


class BotService:
    def __init__(self):
        self._repo = BotRepository()

    def _normalize_provider(self, provider: Optional[str], fallback: str) -> str:
        value = (provider or "").strip().lower()
        return value or fallback

    def _resolve_api_key_env(self, kind: str, provider: str, models: Dict) -> Optional[str]:
        """
        Return an env var name (not the secret) to be resolved server-side by the voice agent.
        This prevents leaking raw API keys into LiveKit JWTs/metadata.
        """
        env_key_name = (
            models.get(f"{kind}_api_key_env")
            or models.get(f"{kind}ApiKeyEnv")
            or models.get(f"{kind}_provider_api_key_env")
        )
        if env_key_name:
            value = str(env_key_name).strip()
            return value or None

        provider_key_name = PROVIDER_DEFAULT_KEY_ENVS.get(kind, {}).get(provider, "")
        return provider_key_name or None

    def _build_voice_runtime_configs(self, bot: Dict) -> Dict:
        models = bot.get("models") or {}

        llm_provider = self._normalize_provider(models.get("llm_provider") or bot.get("provider"), "groq")
        llm_model = models.get("llm") or "llama-3.1-8b-instant"
        llm_api_key_env = self._resolve_api_key_env("llm", llm_provider, models)
        llm_base_url = models.get("llm_base_url") or PROVIDER_DEFAULT_BASE_URL.get(llm_provider)
        llm_config = {
            "provider": llm_provider,
            "model": llm_model,
        }
        if llm_api_key_env:
            llm_config["api_key_env"] = llm_api_key_env
        if llm_base_url:
            llm_config["base_url"] = llm_base_url

        stt_provider = self._normalize_provider(models.get("stt_provider"), "groq")
        stt_model = models.get("stt") or "whisper-large-v3"
        stt_api_key_env = self._resolve_api_key_env("stt", stt_provider, models)
        stt_base_url = models.get("stt_base_url") or PROVIDER_DEFAULT_BASE_URL.get(stt_provider)
        stt_config = {
            "provider": stt_provider,
            "model": stt_model,
            "language": models.get("language"),
        }
        if stt_api_key_env:
            stt_config["api_key_env"] = stt_api_key_env
        if stt_base_url:
            stt_config["base_url"] = stt_base_url
        if stt_provider == "azure":
            stt_config["speech_key_env"] = "AZURE_SPEECH_KEY"
            stt_config["speech_region_env"] = "AZURE_SPEECH_REGION"

        tts_provider = self._normalize_provider(models.get("tts_provider"), "azure")
        tts_voice = models.get("tts") or models.get("voice") or "en-IN-RehaanNeural"
        tts_api_key_env = self._resolve_api_key_env("tts", tts_provider, models)
        tts_config = {
            "provider": tts_provider,
            "voice": tts_voice,
        }
        if tts_api_key_env:
            tts_config["api_key_env"] = tts_api_key_env
        if tts_provider in {"azure", "azure tts"}:
            tts_config["speech_key_env"] = "AZURE_SPEECH_KEY"
            tts_config["speech_region_env"] = "AZURE_SPEECH_REGION"

        return {
            "llm": llm_config,
            "stt": stt_config,
            "tts": tts_config,
        }

    def _prepare_bot_payload(self, payload: Dict) -> Dict:
        """Normalize API payload before persistence."""
        prepared = dict(payload or {})
        voice_settings = dict(prepared.get("voice_settings") or {})
        prompt_variables = prepared.pop("prompt_variables", None)
        if isinstance(prompt_variables, dict) and prompt_variables:
            voice_settings["prompt_variables"] = prompt_variables

        # Prefer structured dynamic_variables list (generic bot author variables).
        dynamic_variables = prepared.pop("dynamic_variables", None)
        if dynamic_variables is None and isinstance(voice_settings.get("dynamic_variables"), (list, dict)):
            dynamic_variables = voice_settings.get("dynamic_variables")
        if dynamic_variables is None and isinstance(voice_settings.get("dynamicVariables"), (list, dict)):
            dynamic_variables = voice_settings.get("dynamicVariables")
        if dynamic_variables is not None:
            try:
                from bot_core.dynamic_variables import defaults_map, normalize_variable_definitions
                normalized = normalize_variable_definitions(dynamic_variables)
                voice_settings["dynamic_variables"] = normalized
                # Seed prompt_variables with optional defaults for legacy consumers.
                defaults = defaults_map(normalized)
                if defaults:
                    existing = dict(voice_settings.get("prompt_variables") or {})
                    existing.update(defaults)
                    voice_settings["prompt_variables"] = existing
            except Exception:
                if isinstance(dynamic_variables, list):
                    voice_settings["dynamic_variables"] = dynamic_variables

        out_of_scope = voice_settings.get("out_of_scope_response") or voice_settings.get("outOfScopeResponse")
        if out_of_scope:
            voice_settings["out_of_scope_response"] = out_of_scope
        prepared["voice_settings"] = voice_settings
        prepared["tools"] = prepared.get("tools") or []
        prepared["validations"] = prepared.get("validations") or []
        return prepared

    def list_prompt_templates(self, channel: str = "voice") -> List[Dict]:
        templates: List[Dict] = []
        channel_dir = PROMPT_TEMPLATES_DIR / channel
        if channel_dir.exists():
            for path in sorted(channel_dir.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                templates.append(
                    {
                        "id": data.get("id") or path.stem,
                        "name": data.get("name") or path.stem,
                        "content": data.get("content") or data.get("system_prompt") or "",
                        "runtime_prompt": data.get("runtime_prompt"),
                        "strict_policy": data.get("strict_policy"),
                        "source": "file",
                    }
                )
        return templates

    def get_tool_catalog(self) -> Dict:
        try:
            from bot_core.tool_catalog import get_tool_catalog, get_validation_presets
            tools = get_tool_catalog()
            presets = get_validation_presets()
        except Exception as exc:
            logger.warning("tool catalog unavailable: %s", exc)
            tools = []
            presets = []
        return {
            "tools": tools,
            "validation_presets": presets,
        }

    def _write_prompt_file(self, bot_data: Dict) -> str:
        provider = bot_data.get('provider') or 'openai'
        prompt_id = bot_data.get('prompt_id') or str(uuid.uuid4())

        provider_dir = PROMPT_TEMPLATES_DIR / provider
        provider_dir.mkdir(parents=True, exist_ok=True)
        prompt_path = provider_dir / f"{prompt_id}.json"
        payload = {
            'prompt_id': prompt_id,
            'bot_id': bot_data.get('bot_id'),
            'bot_name': bot_data.get('bot_name'),
            'campaign_id': bot_data.get('campaign_id'),
            'provider': provider,
            'models': bot_data.get('models') or {},
            'voice_settings': bot_data.get('voice_settings') or {},
            'system_prompt': bot_data.get('system_prompt'),
            'runtime_prompt': bot_data.get('runtime_prompt'),
            'strict_policy': bot_data.get('strict_policy'),
            'tools': bot_data.get('tools') or [],
            'validations': bot_data.get('validations') or [],
            'rag_documents': bot_data.get('rag_documents') or [],
            'temperature': bot_data.get('temperature', 0.7),
            'max_tokens': bot_data.get('max_tokens', 1000),
            'status': bot_data.get('status', 'draft'),
            'credits': bot_data.get('credits') or {},
            'created_at': bot_data.get('created_at') or _now_iso(),
            'updated_at': _now_iso(),
        }
        prompt_path.write_text(json.dumps(payload, indent=2), encoding='utf-8')
        return str(prompt_path)

    def create_bot(self, payload: Dict) -> Dict:
        payload = self._prepare_bot_payload(payload)
        prompt_id = str(uuid.uuid4())
        models = payload.get('models') or {}
        voice_settings = payload.get('voice_settings') or {}
        create_payload = {
            'prompt_id': prompt_id,
            'bot_name': payload.get('bot_name') or f"bot-{prompt_id[:8]}",
            'campaign_id': payload.get('campaign_id'),
            'provider': payload.get('provider', 'openai'),
            'models': models,
            'voice_settings': voice_settings,
            'system_prompt': payload.get('system_prompt', ''),
            'runtime_prompt': payload.get('runtime_prompt'),
            'strict_policy': payload.get('strict_policy'),
            'tools': payload.get('tools') or [],
            'validations': payload.get('validations') or [],
            'rag_documents': payload.get('rag_documents', []),
            'temperature': payload.get('temperature', 0.7),
            'max_tokens': payload.get('max_tokens', 1000),
            'status': payload.get('status', 'draft'),
            'credits': payload.get('credits') or {},
            'prompt_file': None,
            'tenant_id': payload.get('tenant_id'),
        }

        bot = self._repo.create_bot(create_payload)
        if not bot:
            raise ValueError('Failed to create bot')

        prompt_file = self._write_prompt_file(bot)
        updated = self._repo.update_bot(bot['bot_id'], {'prompt_file': prompt_file})
        return updated or bot

    def list_bots(self, campaign_id: Optional[str] = None, provider: Optional[str] = None, tenant_id: Optional[str] = None) -> List[Dict]:
        return self._repo.list_bots(campaign_id=campaign_id, provider=provider, tenant_id=tenant_id)

    def get_bot(self, bot_id: int, tenant_id: Optional[str] = None) -> Optional[Dict]:
        return self._repo.get_bot(bot_id, tenant_id=tenant_id)

    def update_bot(self, bot_id: int, payload: Dict) -> Optional[Dict]:
        payload = self._prepare_bot_payload(payload)
        bot = self._repo.update_bot(bot_id, payload)
        if not bot:
            return None

        prompt_file = self._write_prompt_file(bot)
        refreshed = self._repo.update_bot(bot_id, {'prompt_file': prompt_file})
        try:
            from services.bot_provider_runtime import invalidate_bot_provider_cache
            invalidate_bot_provider_cache(str(bot_id))
        except Exception:
            pass
        return refreshed or bot

    def delete_bot(self, bot_id: int) -> bool:
        ok = self._repo.delete_bot(bot_id)
        if ok:
            try:
                from services.bot_provider_runtime import invalidate_bot_provider_cache

                invalidate_bot_provider_cache(str(bot_id))
            except Exception:
                pass
        return ok

    # def upload_documents(self, bot_id: int, documents: List) -> Optional[Dict]:
    #     saved_documents: List[Dict[str, str]] = []
    #     for upload in documents:
    #         original_name = getattr(upload, 'filename', '') or ''
    #         unique_name = _unique_filename(original_name)
    #         destination = RAG_DOCUMENTS_DIR / unique_name
    #         with destination.open('wb') as out_file:
    #             shutil.copyfileobj(upload.file, out_file)
    #         saved_documents.append({
    #             'original': original_name,
    #             'stored': unique_name,
    #         })

    #     bot = self._repo.upload_documents(bot_id, saved_documents)
    #     if not bot:
    #         return None

    #     if saved_documents:
    #         bot = self._repo.update_bot(bot_id, {'prompt_id': saved_documents[-1].get('stored')}) or bot

    #     rag_service = get_rag_service()
    #     for doc in saved_documents:
    #         try:
    #             rag_service.index_file(
    #                 bot_id=str(bot_id),
    #                 stored_name=doc.get('stored', ''),
    #                 original_name=doc.get('original', ''),
    #                 path=RAG_DOCUMENTS_DIR / doc.get('stored', ''),
    #             )
    #         except Exception as e:
    #             try:
    #                 logger.error(f"RAG index failed for bot_id={bot_id}, file={doc.get('stored')}: {e}")
    #             except Exception:
    #                 pass

    #     prompt_file = self._write_prompt_file(bot)
    #     refreshed = self._repo.update_bot(bot_id, {'prompt_file': prompt_file})
    #     return refreshed or bot
    def upload_documents(self, bot_id: int, documents: List) -> Optional[Dict]:
        saved_documents: List[Dict[str, str]] = []
        rag_service = get_rag_service()

        for upload in documents:
            original_name = getattr(upload, "filename", "") or ""
            unique_name = _unique_filename(original_name)
            destination = RAG_DOCUMENTS_DIR / unique_name

            # 1) save original (pdf/txt/docx/...)
            with destination.open("wb") as out_file:
                shutil.copyfileobj(upload.file, out_file)

            # 2) decide what to store in DB + what to index (prefer .txt)
            stored_for_db = unique_name
            path_for_index = destination

            if destination.suffix.lower() == ".pdf":
                try:
                    from services.rag_service import convert_pdf_to_txt

                    txt_path = convert_pdf_to_txt(destination)  # writes sibling .txt
                    path_for_index = txt_path
                    stored_for_db = txt_path.name
                except Exception as e:
                    logger.error(
                        "PDF→TXT failed bot_id=%s file=%s: %s",
                        bot_id,
                        unique_name,
                        e,
                    )
                    # skip DB entry if convert failed, or keep pdf and skip index
                    continue

            saved_documents.append({
                "original": original_name,
                "stored": stored_for_db,       # .txt name after convert
                "source_file": unique_name,    # original pdf name on disk
            })

            # 3) index the .txt (or original .txt/.md)
            try:
                rag_service.index_file(
                    bot_id=str(bot_id),
                    stored_name=stored_for_db,
                    original_name=original_name,
                    path=path_for_index,
                )
            except Exception as e:
                logger.error(
                    "RAG index failed bot_id=%s file=%s: %s",
                    bot_id, stored_for_db, e,
                )

        if not saved_documents:
            return None

        # 4) DB only once, with .txt names
        bot = self._repo.upload_documents(bot_id, saved_documents)
        if not bot:
            return None

        # DO NOT overwrite prompt_id with document name
        # (remove that update_bot(prompt_id=...) line)

        prompt_file = self._write_prompt_file(bot)
        refreshed = self._repo.update_bot(bot_id, {"prompt_file": prompt_file})
        return refreshed or bot

    def remove_documents(self, bot_id: int, documents: List[str]) -> Optional[Dict]:
        bot = self._repo.get_bot(bot_id)
        if not bot:
            return None

        def doc_key(item: Dict) -> str:
            if isinstance(item, dict):
                return str(item.get("stored") or item.get("name") or item.get("original") or "")
            return str(item or "")

        to_remove = {str(name) for name in (documents or []) if str(name)}
        existing = bot.get("rag_documents") or []
        kept = [item for item in existing if doc_key(item) not in to_remove]

        rag_service = get_rag_service()
        for name in to_remove:
            target = RAG_DOCUMENTS_DIR / name
            if target.exists():
                try:
                    target.unlink()
                except Exception:
                    pass
            try:
                rag_service.remove_document(str(bot_id), name)
            except Exception:
                pass

        bot = self._repo.update_bot(bot_id, {"rag_documents": kept})
        if not bot:
            return None

        last_stored = None
        for item in reversed(kept):
            last_stored = doc_key(item)
            if last_stored:
                break

        if last_stored:
            bot = self._repo.update_bot(bot_id, {"prompt_id": last_stored}) or bot
        prompt_file = self._write_prompt_file(bot)
        refreshed = self._repo.update_bot(bot_id, {"prompt_file": prompt_file})
        return refreshed or bot

    def reindex_documents(self, bot_id: int) -> Optional[Dict]:
        bot = self._repo.get_bot(bot_id)
        if not bot:
            return None
        rag_service = get_rag_service()
        docs = bot.get("rag_documents") or []
        for doc in docs:
            if isinstance(doc, dict):
                stored = doc.get("stored") or doc.get("name") or ""
                original = doc.get("original") or doc.get("name") or stored
            else:
                stored = str(doc)
                original = str(doc)
            if not stored:
                continue
            try:
                rag_service.index_file(
                    bot_id=str(bot_id),
                    stored_name=stored,
                    original_name=original,
                    path=RAG_DOCUMENTS_DIR / stored,
                )
            except Exception as e:
                try:
                    logger.error(f"RAG reindex failed for bot_id={bot_id}, file={stored}: {e}")
                except Exception:
                    pass
        return bot

    def add_website(self, bot_id: int, url: str, refresh_hours: int) -> Dict:
        from services.website_knowledge import normalize_website_url

        bot = self._repo.get_bot(bot_id)
        if not bot:
            raise ValueError("Bot not found")
        sources = list(bot.get("website_sources") or [])
        if len(sources) >= 5:
            raise ValueError("A bot can have at most 5 websites")
        normalized = normalize_website_url(url)
        if any(str(item.get("url") or "").rstrip("/") == normalized.rstrip("/") for item in sources if isinstance(item, dict)):
            raise ValueError("That website is already added")
        hours = _refresh_hours(refresh_hours)
        source_id = uuid.uuid4().hex[:12]
        sources.append({
            "id": source_id,
            "url": normalized,
            "refresh_hours": hours,
            "enabled": True,
            "status": "pending",
            "page_count": 0,
            "content_hash": "",
            "stored_name": f"bot{bot_id}_web_{source_id}.txt",
            "last_synced_at": None,
            "next_sync_at": None,
            "error": None,
            "warning": None,
        })
        saved = self._repo.update_bot(bot_id, {"website_sources": sources})
        if not saved:
            raise ValueError("Bot not found")
        return self.sync_website(bot_id, source_id)

    def update_website(self, bot_id: int, source_id: str, refresh_hours: Optional[int] = None, enabled: Optional[bool] = None) -> Dict:
        bot = self._repo.get_bot(bot_id)
        if not bot:
            raise ValueError("Bot not found")
        sources = list(bot.get("website_sources") or [])
        found = False
        for item in sources:
            if not isinstance(item, dict) or str(item.get("id")) != str(source_id):
                continue
            found = True
            if refresh_hours is not None:
                item["refresh_hours"] = _refresh_hours(refresh_hours)
                if item.get("last_synced_at"):
                    item["next_sync_at"] = _iso_after_hours(item["last_synced_at"], item["refresh_hours"])
            if enabled is not None:
                item["enabled"] = bool(enabled)
        if not found:
            raise ValueError("Website not found")
        saved = self._repo.update_bot(bot_id, {"website_sources": sources})
        if not saved:
            raise ValueError("Bot not found")
        return saved

    def remove_website(self, bot_id: int, source_id: str) -> Dict:
        bot = self._repo.get_bot(bot_id)
        if not bot:
            raise ValueError("Bot not found")
        sources = list(bot.get("website_sources") or [])
        kept = []
        removed = None
        for item in sources:
            if isinstance(item, dict) and str(item.get("id")) == str(source_id):
                removed = item
            else:
                kept.append(item)
        if removed is None:
            raise ValueError("Website not found")
        stored = str(removed.get("stored_name") or "")
        if stored:
            self.remove_documents(bot_id, [stored])
            target = RAG_DOCUMENTS_DIR / stored
            if target.exists():
                try:
                    target.unlink()
                except Exception:
                    pass
        saved = self._repo.update_bot(bot_id, {"website_sources": kept})
        if not saved:
            raise ValueError("Bot not found")
        return saved

    def sync_website(self, bot_id: int, source_id: str) -> Dict:
        from services.website_knowledge import WebsiteFetchError, crawl_website

        bot = self._repo.get_bot(bot_id)
        if not bot:
            raise ValueError("Bot not found")
        sources = list(bot.get("website_sources") or [])
        source = next((item for item in sources if isinstance(item, dict) and str(item.get("id")) == str(source_id)), None)
        if source is None:
            raise ValueError("Website not found")
        stored = str(source.get("stored_name") or f"bot{bot_id}_web_{source_id}.txt")
        source["stored_name"] = stored
        try:
            crawled = crawl_website(str(source.get("url") or ""))
        except WebsiteFetchError as exc:
            source["status"] = "error"
            source["error"] = str(exc)
            source["next_sync_at"] = _iso_after_hours(_utc_now(), 1)
            saved = self._repo.update_bot(bot_id, {"website_sources": sources})
            return saved or bot
        text = str(crawled.get("text") or "")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        now = _utc_now()
        source["page_count"] = int(crawled.get("page_count") or 0)
        source["warning"] = crawled.get("warning") or None
        source["error"] = None
        source["last_synced_at"] = now
        source["next_sync_at"] = _iso_after_hours(now, int(source.get("refresh_hours") or 24))
        if digest == source.get("content_hash") and (RAG_DOCUMENTS_DIR / stored).exists():
            source["status"] = "unchanged"
            saved = self._repo.update_bot(bot_id, {"website_sources": sources})
            return saved or bot
        path = RAG_DOCUMENTS_DIR / stored
        path.write_text(text, encoding="utf-8")
        try:
            get_rag_service().index_file(
                bot_id=str(bot_id),
                stored_name=stored,
                original_name=str(source.get("url") or stored),
                path=path,
            )
        except Exception as exc:
            logger.error("Website RAG index failed bot_id=%s url=%s: %s", bot_id, source.get("url"), exc)
            source["status"] = "error"
            source["error"] = "The page was read, but indexing failed"
            saved = self._repo.update_bot(bot_id, {"website_sources": sources})
            return saved or bot
        source["content_hash"] = digest
        source["status"] = "synced" if not source.get("warning") else "partial"
        docs = list(bot.get("rag_documents") or [])
        if not any((isinstance(doc, dict) and doc.get("stored") == stored) or doc == stored for doc in docs):
            docs.append({
                "original": source.get("url"),
                "stored": stored,
                "source": "website",
                "website_id": source_id,
            })
        saved = self._repo.update_bot(bot_id, {"website_sources": sources, "rag_documents": docs})
        return saved or bot

    def refresh_due_websites(self) -> None:
        bots = self._repo.list_bots()
        now = datetime.now(timezone.utc)
        for bot in bots:
            bot_id = int(bot.get("bot_id") or 0)
            for source in bot.get("website_sources") or []:
                if not isinstance(source, dict) or source.get("enabled") is False:
                    continue
                if not _source_due(source, now):
                    continue
                key = f"{bot_id}:{source.get('id')}"
                if key in _WEBSITE_SYNCING:
                    continue
                _WEBSITE_SYNCING.add(key)
                try:
                    self.sync_website(bot_id, str(source.get("id")))
                except Exception as exc:
                    logger.warning("Scheduled website refresh failed bot_id=%s id=%s: %s", bot_id, source.get("id"), exc)
                finally:
                    _WEBSITE_SYNCING.discard(key)

    def get_provider_models(self, provider_name: str) -> Dict[str, List[str]]:
        return PROVIDER_MODELS.get(provider_name, PROVIDER_MODELS['openai'])

    def get_bot_usage(self, bot_id: int) -> Optional[Dict]:
        bot = self._repo.get_bot(bot_id)
        if not bot:
            return None

        credits = bot.get('credits') or {}
        llm_limit = float(credits.get('llm_credit_limit') or 0)
        llm_used = float(credits.get('llm_credit_used') or 0)
        stt_limit = float(credits.get('stt_credit_limit') or 0)
        stt_used = float(credits.get('stt_credit_used') or 0)
        tts_limit = float(credits.get('tts_credit_limit') or 0)
        tts_used = float(credits.get('tts_credit_used') or 0)

        def pct(used: float, limit: float) -> float:
            if limit <= 0:
                return 0.0
            return min((used / limit) * 100, 100.0)

        usage = {
            'bot_id': bot_id,
            'llm': {'used': llm_used, 'limit': llm_limit, 'percent': pct(llm_used, llm_limit)},
            'stt': {'used': stt_used, 'limit': stt_limit, 'percent': pct(stt_used, stt_limit)},
            'tts': {'used': tts_used, 'limit': tts_limit, 'percent': pct(tts_used, tts_limit)},
        }
        usage['limit_exceeded'] = any(
            item['percent'] >= 100.0 for item in (usage['llm'], usage['stt'], usage['tts'])
        )
        return usage

    def test_bot(self, bot_id: int, message: str, session_id: Optional[str] = None) -> Optional[Dict]:
        bot = self._repo.get_bot(bot_id)
        if not bot:
            return None

        text = (message or "").strip()
        if not text:
            return {
                "session_id": session_id or str(uuid.uuid4()),
                "bot_id": bot_id,
                "response": "Please enter a message to test the bot.",
                "metrics": {"latency_ms": 0, "tokens": 0},
            }

        bot_name = bot.get("bot_name") or "Bot"
        response = f"[{bot_name}] I received: {text}"
        if bot.get("system_prompt"):
            response = f"{response}. Following configured prompt behavior."

        return {
            "session_id": session_id or str(uuid.uuid4()),
            "bot_id": bot_id,
            "response": response,
            "metrics": {
                "latency_ms": random.randint(120, 620),
                "tokens": random.randint(20, 180),
            },
        }

    def create_voice_test_session(self, bot_id: int) -> Optional[Dict]:
        bot = self._repo.get_bot(bot_id)
        if not bot:
            return None

        room_name = f"bot-test-{bot_id}-{uuid.uuid4().hex[:8]}"
        identity = f"admin-tester-{uuid.uuid4().hex[:8]}"
        runtime_configs = self._build_voice_runtime_configs(bot)
        ttl = timedelta(minutes=20)
        voice_test_agent_name = os.environ.get("VOICE_TEST_AGENT_NAME", "voice-test-agent").strip() or "voice-test-agent"

        room_metadata = {
            "mode": "voice-test",
            "bot_id": str(bot_id),
            "template_id": str(bot.get("prompt_id") or ""),
            "stt_config": runtime_configs["stt"],
            "llm_config": runtime_configs["llm"],
            "tts_config": runtime_configs["tts"],
        }

        dispatch = agent_dispatch.RoomAgentDispatch(
            agent_name=voice_test_agent_name,
            metadata=json.dumps({"mode": "voice-test", "bot_id": str(bot_id)}),
        )
        room_config = room_proto.RoomConfiguration(
            name=room_name,
            metadata=json.dumps(room_metadata),
            agents=[dispatch],
        )

        token = (
            AccessToken(
                api_key=get_livekit_api_key(),
                api_secret=get_livekit_api_secret(),
            )
            .with_identity(identity)
            .with_name(bot.get("bot_name") or f"bot-{bot_id}")
            .with_ttl(ttl)
            .with_attributes(
                {
                    "bot_id": str(bot_id),
                    "mode": "voice-test",
                }
            )
            .with_room_config(room_config)
            .with_grants(
                VideoGrants(
                    room_join=True,
                    room=room_name,
                    can_publish=True,
                    can_subscribe=True,
                )
            )
        )

        return {
            "bot_id": bot_id,
            "bot_name": bot.get("bot_name"),
            "room_name": room_name,
            "identity": identity,
            "ws_url": get_livekit_ws_url(),
            "token": token.to_jwt(),
            "expires_at": (datetime.utcnow() + ttl).isoformat() + "Z",
            "configs": {
                "llm": {
                    "provider": runtime_configs["llm"].get("provider"),
                    "model": runtime_configs["llm"].get("model"),
                },
                "stt": {
                    "provider": runtime_configs["stt"].get("provider"),
                    "model": runtime_configs["stt"].get("model"),
                },
                "tts": {
                    "provider": runtime_configs["tts"].get("provider"),
                    "voice": runtime_configs["tts"].get("voice"),
                },
            },
        }


_bot_service: Optional[BotService] = None


def get_bot_service() -> BotService:
    global _bot_service
    if _bot_service is None:
        _bot_service = BotService()
    return _bot_service
