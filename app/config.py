import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Motor de IA para leer folletos: gemini (gratis) | ollama (local, gratis) | anthropic (de pago)
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").strip().lower()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite").strip()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").strip().rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b").strip()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5").strip()

# Pausa entre peticiones (los planes gratuitos limitan las peticiones por minuto)
REQUEST_DELAY_SECONDS = float(os.getenv("REQUEST_DELAY_SECONDS", "7"))
MAX_PAGES_PER_CATALOG = int(os.getenv("MAX_PAGES_PER_CATALOG", "10"))

CATALOGS_DIR = BASE_DIR / "catalogs"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def provider_error() -> str | None:
    """Devuelve un mensaje si el motor de IA elegido no está bien configurado."""
    if LLM_PROVIDER == "gemini" and not GEMINI_API_KEY:
        return "Falta GEMINI_API_KEY en backend/.env (clave gratuita de Google AI Studio)."
    if LLM_PROVIDER == "anthropic" and not ANTHROPIC_API_KEY:
        return "Falta ANTHROPIC_API_KEY en backend/.env."
    if LLM_PROVIDER not in ("gemini", "ollama", "anthropic"):
        return f"LLM_PROVIDER='{LLM_PROVIDER}' no válido. Usa gemini, ollama o anthropic."
    return None
