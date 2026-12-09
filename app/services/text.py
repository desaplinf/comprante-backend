import re
import unicodedata


def normalize(text: str) -> str:
    """Minúsculas, sin acentos ni signos: 'Leche Entera 1 L.' -> 'leche entera 1 l'."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9]+", " ", text.lower())
    return text.strip()
