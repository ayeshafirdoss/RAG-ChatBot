# llm_engine.py

from langchain_groq import ChatGroq
from config import GROQ_API_KEY

llm = ChatGroq(
    api_key=GROQ_API_KEY,
    model="llama-3.1-8b-instant",
    temperature=0.6,
    max_tokens=60
)

def generate(session, text):
    history = "\n".join(session.memory)

    prompt = f"""
You are a natural voice assistant.
Reply short (max 1 sentence).

Conversation:
{history}

User: {text}
"""

    res = llm.invoke(prompt).content

    session.memory.append(f"User: {text}")
    session.memory.append(f"Bot: {res}")

    return res