"""Lanza la recogida en GitHub Actions desde el servidor (Render no puede ejecutar el navegador)."""
import logging

import httpx

from .. import config

log = logging.getLogger("comprante.remote")


def remote_enabled() -> bool:
    return bool(config.GITHUB_TOKEN and config.GITHUB_REPO)


def dispatch_collection(source_ids: list[int] | None = None, force: bool = False,
                        only_uploads: bool = False) -> tuple[bool, str]:
    """Pide a GitHub Actions que ejecute el workflow de recogida. Devuelve (ok, mensaje)."""
    if not remote_enabled():
        return False, "Falta configurar GITHUB_TOKEN y GITHUB_REPO en el servidor."
    url = (f"https://api.github.com/repos/{config.GITHUB_REPO}/actions/workflows/"
           f"{config.GITHUB_WORKFLOW}/dispatches")
    inputs = {"force": bool(force), "sources": ",".join(str(i) for i in (source_ids or [])),
              "only_uploads": bool(only_uploads)}
    try:
        r = httpx.post(
            url,
            json={"ref": config.GITHUB_REF, "inputs": inputs},
            headers={
                "Authorization": f"Bearer {config.GITHUB_TOKEN}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=20,
        )
    except httpx.HTTPError as exc:
        return False, f"No se pudo contactar con GitHub: {exc}"
    if r.status_code == 204:
        log.info("Recogida lanzada en GitHub Actions: %s", inputs)
        return True, "Recogida lanzada. Tardará unos minutos."
    log.warning("GitHub %s: %s", r.status_code, r.text[:300])
    return False, f"GitHub respondió {r.status_code}: {r.text[:200]}"
