"""Motores de IA intercambiables para leer folletos: Gemini (gratis), Ollama (local) o Claude."""
import base64
import logging
import time

import httpx

from .. import config
from .extractor import CLASSIFY_PROMPT, SYSTEM_PROMPT, parse_json_array, user_text

log = logging.getLogger("comprante.providers")


class Provider:
    name = ""
    min_interval = 0.0
    _last = 0.0

    def _wait(self) -> None:
        delta = time.monotonic() - self._last
        if delta < self.min_interval:
            time.sleep(self.min_interval - delta)
        self._last = time.monotonic()

    def from_image(self, data: bytes, media_type: str, store: str) -> list[dict]:
        raise NotImplementedError

    def from_text(self, text: str, store: str, extra: str = "") -> list[dict]:
        raise NotImplementedError

    def classify(self, items: list[tuple[int, str]]) -> list[dict]:
        """[(id, nombre)] -> [{"id": .., "category": ..}]"""
        raise NotImplementedError


# ------------------------------- Gemini (gratis) ----------------------------

class GeminiProvider(Provider):
    name = "gemini"

    def __init__(self) -> None:
        self.min_interval = config.REQUEST_DELAY_SECONDS

    def _call(self, parts: list[dict], system: str = SYSTEM_PROMPT) -> list[dict]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "maxOutputTokens": 8192,
            },
        }
        for attempt in range(1, 6):
            self._wait()
            r = httpx.post(url, json=body, headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=120)
            if r.status_code in (429, 500, 503):
                if "PerDay" in r.text or "limit: 0" in r.text:
                    raise RuntimeError(
                        "Se ha agotado el cupo gratuito diario de Gemini (o ese modelo no tiene cupo gratis). "
                        "Prueba otro modelo en GEMINI_MODEL o espera al día siguiente."
                    )
                wait = 20 * attempt
                log.warning("Gemini %s; reintento %d/5 en %ds", r.status_code, attempt, wait)
                time.sleep(wait)
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Gemini {r.status_code}: {r.text[:300]}")
            try:
                parts_out = r.json()["candidates"][0]["content"]["parts"]
            except (KeyError, IndexError, ValueError):
                return []
            return parse_json_array("".join(p.get("text", "") for p in parts_out))
        raise RuntimeError("Gemini no responde por límite de uso. Inténtalo de nuevo más tarde.")

    def classify(self, items: list[tuple[int, str]]) -> list[dict]:
        listado = "\n".join(f"{i}: {n}" for i, n in items)
        return self._call([{"text": listado}], system=CLASSIFY_PROMPT)

    def from_image(self, data: bytes, media_type: str, store: str) -> list[dict]:
        b64 = base64.standard_b64encode(data).decode()
        return self._call([
            {"inline_data": {"mime_type": media_type, "data": b64}},
            {"text": user_text(store) + " Extrae todas las ofertas de esta página del folleto."},
        ])

    def from_text(self, text: str, store: str, extra: str = "") -> list[dict]:
        return self._call([{"text": f"{user_text(store, extra)}\nTexto de la web:\n\n{text}"}])


# ------------------------------- Ollama (local) -----------------------------

class OllamaProvider(Provider):
    name = "ollama"

    def _call(self, content: str, images: list[str] | None = None) -> list[dict]:
        message = {"role": "user", "content": content}
        if images:
            message["images"] = images
        body = {
            "model": config.OLLAMA_MODEL,
            "stream": False,
            "options": {"temperature": 0},
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, message],
        }
        try:
            r = httpx.post(f"{config.OLLAMA_URL}/api/chat", json=body, timeout=900)
        except httpx.ConnectError:
            raise RuntimeError("No se puede conectar con Ollama. ¿Está instalado y en marcha?")
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama {r.status_code}: {r.text[:300]}")
        return parse_json_array(r.json().get("message", {}).get("content", ""))

    def from_image(self, data: bytes, media_type: str, store: str) -> list[dict]:
        b64 = base64.standard_b64encode(data).decode()
        return self._call(user_text(store) + " Extrae todas las ofertas de esta página del folleto.", [b64])

    def from_text(self, text: str, store: str, extra: str = "") -> list[dict]:
        return self._call(f"{user_text(store, extra)}\nTexto de la web:\n\n{text}")


# ------------------------------- Claude (de pago) ---------------------------

class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self) -> None:
        import anthropic  # import perezoso
        self.client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)

    def _call(self, content) -> list[dict]:
        resp = self.client.messages.create(
            model=config.ANTHROPIC_MODEL,
            max_tokens=8000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": content}],
        )
        return parse_json_array("".join(b.text for b in resp.content if getattr(b, "type", "") == "text"))

    def from_image(self, data: bytes, media_type: str, store: str) -> list[dict]:
        b64 = base64.standard_b64encode(data).decode()
        return self._call([
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": b64}},
            {"type": "text", "text": user_text(store) + " Extrae todas las ofertas de esta página del folleto."},
        ])

    def from_text(self, text: str, store: str, extra: str = "") -> list[dict]:
        return self._call(f"{user_text(store, extra)}\nTexto de la web:\n\n{text}")


def get_provider() -> Provider:
    error = config.provider_error()
    if error:
        raise RuntimeError(error)
    return {"gemini": GeminiProvider, "ollama": OllamaProvider, "anthropic": AnthropicProvider}[config.LLM_PROVIDER]()
