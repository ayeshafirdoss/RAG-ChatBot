import os
import json
import base64
import asyncio
from fastapi import FastAPI, WebSocket

import azure.cognitiveservices.speech as speechsdk
from groq import Groq

from dotenv import load_dotenv
from pathlib import Path

# Load local environment configuration
PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / "config" / ".env"

load_dotenv(ENV_FILE)

app = FastAPI()

# ---------------- CONFIG ---------------- #


# ---------------- CONFIG ---------------- #

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
AZURE_KEY = os.getenv("AZURE_SPEECH_KEY")
AZURE_REGION = os.getenv("AZURE_SPEECH_REGION", "centralindia")

if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY is missing")

if not AZURE_KEY:
    raise ValueError("AZURE_SPEECH_KEY is missing")

if not AZURE_REGION:
    raise ValueError("AZURE_SPEECH_REGION is missing")

groq = Groq(api_key=GROQ_API_KEY)

speech_config = speechsdk.SpeechConfig(
    subscription=AZURE_KEY,
    region=AZURE_REGION
)

speech_config.speech_synthesis_voice_name = "en-IN-AartiNeural"

speech_config.set_speech_synthesis_output_format(
    speechsdk.SpeechSynthesisOutputFormat.Raw8Khz16BitMonoPcm
)


if not AZURE_KEY or not AZURE_REGION:
    raise ValueError("Azure credentials missing")

speech_config = speechsdk.SpeechConfig(
    subscription=AZURE_KEY,
    region=AZURE_REGION
)
speech_config.speech_synthesis_voice_name = "en-IN-AartiNeural"
speech_config.set_speech_synthesis_output_format(
    speechsdk.SpeechSynthesisOutputFormat.Raw8Khz16BitMonoPcm
)

# ---------------- SESSION STORE ---------------- #
sessions = {}

# ---------------- LLM ---------------- #
async def call_llm(user_text, session):
    prompt = f"""
You are a telecom voice assistant.

Rules:
- Reply in 1 short sentence
- Natural spoken tone
- Keep it concise

Context:
intent: {session.get("intent")}
step: {session.get("step")}

User: {user_text}
Bot:
"""

    response = groq.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        max_tokens=60
    )

    return response.choices[0].message.content.strip()

# ---------------- TTS ---------------- #
# def synthesize(text):
#     synthesizer = speechsdk.SpeechSynthesizer(
#         speech_config=speech_config,
#         audio_config=None
#     )

#     result = synthesizer.speak_text_async(text).get()

#     if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
#         return result.audio_data
#     return None

import audioop

def synthesize(text):
    synthesizer = speechsdk.SpeechSynthesizer(
        speech_config=speech_config,
        audio_config=None
    )

    result = synthesizer.speak_text_async(text).get()

    if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
        return None

    wav_bytes = result.audio_data
    pcm_data = wav_bytes[44:]
    mulaw_data = audioop.lin2ulaw(pcm_data, 2)

    return mulaw_data

# ---------------- PIPELINE ---------------- #
async def pipeline_loop(ws, queue, session):

    while True:
        audio_bytes = await queue.get()

        # 👉 TODO: Replace with Azure streaming STT
        user_text = "hello"

        print("USER:", user_text)

        bot_reply = await call_llm(user_text, session)
        print("BOT:", bot_reply)

        audio = synthesize(bot_reply)

        if audio:
            await ws.send_json({
                "event": "media",
                "media": {
                    "payload": base64.b64encode(audio).decode()
                }
            })

# ---------------- WEBSOCKET ---------------- #
@app.websocket("/media-stream")
async def media_stream(ws: WebSocket):
    await ws.accept()

    call_id = None
    queue = None
    pipeline_task = None

    try:
        while True:
            msg = await ws.receive()

            # -------- TEXT MESSAGE -------- #
            if "text" in msg:
                data = json.loads(msg["text"])
                event = data.get("event")

                print("EVENT:", data)

                # -------- CONNECTED -------- #
                if event == "connected":
                    call_id = data.get("room") or str(id(ws))
                    sessions[call_id] = {
                        "intent": None,
                        "step": "start"
                    }
                    print("CALL CONNECTED:", call_id)

                # -------- START -------- #
                elif event == "start":
                    queue = asyncio.Queue()
                    pipeline_task = asyncio.create_task(
                        pipeline_loop(ws, queue, sessions[call_id])
                    )

                # -------- MEDIA (JSON BASE64) -------- #
                elif event == "media":
                    payload = data["media"]["payload"]
                    audio = base64.b64decode(payload)

                    if queue:
                        await queue.put(audio)

                # -------- DTMF -------- #
                elif event == "dtmf":
                    digit = data.get("digit")
                    session = sessions.get(call_id)

                    print("DTMF:", digit)

                    if digit == "1":
                        session["intent"] = "sales"
                    elif digit == "2":
                        session["intent"] = "support"

                # -------- CLEAR (BARGE-IN) -------- #
                elif event == "clear":
                    print("INTERRUPT RECEIVED")

                    if pipeline_task:
                        pipeline_task.cancel()

                    # restart pipeline
                    queue = asyncio.Queue()
                    pipeline_task = asyncio.create_task(
                        pipeline_loop(ws, queue, sessions[call_id])
                    )

                # -------- STOP -------- #
                elif event == "stop":
                    print("CALL ENDED")

                    if pipeline_task:
                        pipeline_task.cancel()

                    break

            # -------- BINARY AUDIO (LiveKit direct) -------- #
            elif "bytes" in msg:
                if queue:
                    await queue.put(msg["bytes"])

    except Exception as e:
        print("ERROR:", e)

    finally:
        if call_id in sessions:
            del sessions[call_id]

        print("Connection closed")