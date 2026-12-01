"""Sarvam AI STT/TTS HTTP clients for the modular voicebot."""
from __future__ import annotations

import base64
import io
import logging
import wave
from typing import Optional

import aiohttp

from services.voicebot.audio import wav_bytes_to_pcm16

logger = logging.getLogger(__name__)


class SarvamSTT:
    """Speech-to-Text using Sarvam AI REST API."""

    def __init__(
        self,
        api_key: str,
        api_url: str = "https://api.sarvam.ai",
        stt_model: str = "saarika:v2.5",
        sample_rate: int = 8000,
    ):
        self.api_key = api_key
        self.api_url = api_url.rstrip("/")
        self.stt_model = stt_model
        self.sample_rate = sample_rate

    async def transcribe(self, audio_bytes: bytes, language_code: str = "en-IN") -> Optional[str]:
        if not self.api_key:
            logger.error("Sarvam API key not configured")
            return None
        if not audio_bytes:
            return None

        try:
            wav_bytes = self._pcm_to_wav(audio_bytes)
            headers = {
                "api-subscription-key": self.api_key,
            }
            form = aiohttp.FormData()
            form.add_field(
                "file",
                wav_bytes,
                filename="audio.wav",
                content_type="audio/wav",
            )
            form.add_field("model", self.stt_model)
            form.add_field("language_code", language_code)

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{self.api_url}/speech-to-text",
                    headers=headers,
                    data=form,
                ) as response:
                    if response.status == 200:
                        result = await response.json()
                        transcript = (result.get("transcript") or "").strip()
                        if transcript:
                            logger.info("Sarvam STT: '%s'", transcript)
                        else:
                            logger.debug(
                                "Sarvam STT: empty transcript for %s bytes (model=%s)",
                                len(audio_bytes),
                                self.stt_model,
                            )
                        return transcript or None
                    error_text = await response.text()
                    logger.error("Sarvam STT failed: %s - %s", response.status, error_text)
                    return None
        except Exception as exc:
            logger.error("Sarvam STT exception: %s", exc, exc_info=True)
            return None

    def _pcm_to_wav(self, pcm_data: bytes) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(self.sample_rate)
            wav_file.writeframes(pcm_data)
        return buffer.getvalue()


class SarvamTTS:
    """Text-to-Speech using Sarvam AI REST API."""

    def __init__(
        self,
        api_key: str,
        api_url: str = "https://api.sarvam.ai",
        tts_model: str = "bulbul:v3",
        sample_rate: int = 8000,
    ):
        self.api_key = api_key
        self.api_url = api_url.rstrip("/")
        self.tts_model = tts_model
        self.sample_rate = sample_rate

    async def synthesize(
        self,
        text: str,
        voice: str = "meera",
        language_code: str = "en-IN",
    ) -> Optional[bytes]:
        if not self.api_key:
            logger.error("Sarvam API key not configured")
            return None
        if not text or not text.strip():
            return None

        try:
            headers = {
                "api-subscription-key": self.api_key,
                "Content-Type": "application/json",
            }
            payload = {
                "model": self.tts_model,
                "language_code": language_code,
                "text": text,
                "sample_rate": self.sample_rate,
                "voice": voice,
                "speaker": voice,
            }
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{self.api_url}/text-to-speech",
                    headers=headers,
                    json=payload,
                ) as response:
                    response_text = await response.text()
                    if response.status != 200:
                        logger.error("Sarvam TTS failed: %s - %s", response.status, response_text)
                        return None

                    result = await response.json()
                    audios = result.get("audios") or []
                    audio_base64 = audios[0] if audios else result.get("audio_data") or ""
                    if not audio_base64:
                        logger.error("Sarvam TTS: no audio in response keys=%s", list(result.keys()))
                        return None

                    wav_bytes = base64.b64decode(audio_base64)
                    pcm_bytes = self._wav_to_pcm(wav_bytes)
                    logger.info("Sarvam TTS synthesized %s bytes for '%s...'", len(pcm_bytes), text[:50])
                    return pcm_bytes
        except Exception as exc:
            logger.error("Sarvam TTS exception: %s", exc, exc_info=True)
            return None

    def _wav_to_pcm(self, wav_data: bytes) -> bytes:
        return wav_bytes_to_pcm16(wav_data, target_rate=self.sample_rate)
