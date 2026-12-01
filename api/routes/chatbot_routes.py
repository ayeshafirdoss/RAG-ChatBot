"""Re-export chatbot router from the self-contained feature module."""
from api.chatbot.router import router

__all__ = ["router"]
