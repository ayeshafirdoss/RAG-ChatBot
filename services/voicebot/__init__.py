"""
Modular production voice bot package.

Modular package split from ``services/voicebot_service.py`` (monolith kept unchanged).

Run:
    python run_voicebot.py
    python -m services.voicebot
"""

__all__ = [
    "WebSocketConnection",
    "handle_websocket_connection",
    "main",
]
