# tts.py

import azure.cognitiveservices.speech as speechsdk
from config import AZURE_SPEECH_KEY, AZURE_REGION

def synthesize(text, sample_rate=8000):
    speech_config = speechsdk.SpeechConfig(
        subscription=AZURE_SPEECH_KEY,
        region=AZURE_REGION
    )

    if sample_rate == 8000:
        fmt = speechsdk.SpeechSynthesisOutputFormat.Raw8Khz16BitMonoPcm
    else:
        fmt = speechsdk.SpeechSynthesisOutputFormat.Raw16Khz16BitMonoPcm

    speech_config.set_speech_synthesis_output_format(fmt)

    synthesizer = speechsdk.SpeechSynthesizer(
        speech_config=speech_config,
        audio_config=None
    )

    result = synthesizer.speak_text_async(text).get()
    return result.audio_data