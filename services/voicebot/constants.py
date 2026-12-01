"""Audio and logging constants for the voice bot."""

MODEL_TOKEN_PRICING_PER_MILLION = {
    "llama-3.1-8b-instant": {"input": 0.05, "output": 0.08},
}


SAMPLE_RATE = 8000


CHUNK_MS = 20


CHUNK_PCM_BYTES = int(SAMPLE_RATE * 2 * CHUNK_MS / 1000)


CHUNK_ULAW_BYTES = int(SAMPLE_RATE * CHUNK_MS / 1000)

# Brief acoustic echo guard after TTS finishes streaming (playback already happened in real time).
STT_POST_TTS_ECHO_GUARD_S = 0.35

LOG_TEXT_PREVIEW = 80


MAX_MESSAGE_LOG_LENGTH = 512
