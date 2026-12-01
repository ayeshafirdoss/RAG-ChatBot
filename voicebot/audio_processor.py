# audio_processor.py

import time
from config import VAD_SILENCE_MS

class AudioProcessor:
    def __init__(self):
        self.buffer = bytearray()
        self.last_voice_time = time.time()

    def add_audio(self, chunk):
        if any(b != 0 for b in chunk):  # ignore silent frames
            self.last_voice_time = time.time()

        self.buffer.extend(chunk)

    def is_silence(self):
        return (time.time() - self.last_voice_time) * 1000 > VAD_SILENCE_MS

    def get_chunk(self):
        data = bytes(self.buffer)
        self.buffer.clear()
        return data