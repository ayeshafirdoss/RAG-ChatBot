# intent_engine.py

from rapidfuzz import process
from config import INTENT_THRESHOLD

INTENTS = {
    "balance": ["balance", "account balance"],
    "agent": ["talk to agent", "human", "agent", "representative"],
    "transfer": ["transfer", "connect me to agent", "connect me", "escalate"],
    "goodbye": [
        "good bye",
        "goodbye",
        "bye",
        "not interested",
        "end call",
        "hang up",
        "disconnect",
        "connect me later",
        "call me later",
        "talk later",
        "not now",
        "stop",
        "exit",
    ],
}

RESPONSES = {
    "balance": "Your balance is 5000 rupees.",
    "agent": "Connecting you to an agent.",
    "transfer": "Sure, I will connect you to an agent now.",
    "goodbye": "Thank you for your time. Please feel free to connect again. Goodbye!"
}

def detect_intent(text):
    best_intent = None
    best_score = 0

    for intent, phrases in INTENTS.items():
        match, score, _ = process.extractOne(text, phrases)
        if score > best_score:
            best_score = score
            best_intent = intent

    if best_score >= INTENT_THRESHOLD:
        return best_intent

    return None
