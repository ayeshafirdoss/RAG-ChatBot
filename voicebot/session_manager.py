# session_manager.py

from collections import deque

class Session:
    def __init__(self, call_id, stream_sid):
        self.call_id = call_id
        self.stream_sid = stream_sid

        self.memory = deque(maxlen=3)
        self.audio_buffer = bytearray()

        self.sequence_number = 1

        self.is_speaking = False
        self.stop_audio = False

        self.sample_rate = 8000
        self.last_stt_time = 0.0
        self.playback_task = None

sessions = {}

def create_session(call_id, stream_sid):
    session = Session(call_id, stream_sid)
    sessions[call_id] = session
    return session

def get_session(call_id):
    return sessions.get(call_id)

def clear_session(call_id):
    sessions.pop(call_id, None)
