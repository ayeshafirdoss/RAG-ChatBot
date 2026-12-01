# audio_utils.py

from config import FRAME_DURATION_MS

def split_frames(audio_bytes, sample_rate):
    # 16-bit PCM mono: 2 bytes per sample
    bytes_per_sample = 2
    frame_size = int(sample_rate * (FRAME_DURATION_MS / 1000.0) * bytes_per_sample)
    if frame_size <= 0:
        frame_size = 320

    for i in range(0, len(audio_bytes), frame_size):
        chunk = audio_bytes[i:i + frame_size]

        if len(chunk) < frame_size:
            chunk += b'\x00' * (frame_size - len(chunk))

        yield chunk
