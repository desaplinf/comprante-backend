"""Recoge las ofertas de todas las fuentes activas desde la consola o GitHub Actions.

Uso (en backend, con el entorno virtual activo):
    python -m app.collect_cli            # recoge lo que haya cambiado
    python -m app.collect_cli --force    # fuerza todas las fuentes
    python -m app.collect_cli --sources 3,5   # solo esas fuentes (lo usa la recogida bajo demanda)
"""
import asyncio
import inspect
import logging
import sys

from . import config
from .database import SessionLocal, ensure_schema
from .routers.centers import ensure_centers
from .services.collector import active_source_ids, process_pending_uploads, purge_expired, run_collection_many

log = logging.getLogger("collect_cli")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    error = config.provider_error()
    if error:
        log.error(error)
        return 1

    ensure_schema()
    force = "--force" in sys.argv
    wanted: list[int] = []
    if "--sources" in sys.argv:
        i = sys.argv.index("--sources")
        raw = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        wanted = [int(x) for x in raw.split(",") if x.strip().isdigit()]

    # Primero los PDF subidos desde el ordenador
    n = process_pending_uploads()
    if n:
        log.info("PDF subidos tratados: %d", n)
    if "--only-uploads" in sys.argv:
        return 0

    with SessionLocal() as db:
        ensure_centers(db)
        removed = purge_expired(db)
        if removed:
            log.info("Quitados %d catálogos/ofertas caducados", removed)
        ids = wanted or active_source_ids(db)
    if not ids:
        log.warning("No hay fuentes activas. Nada que recoger.")
        return 0

    log.info("Recogiendo %d fuentes (force=%s)", len(ids), force)
    result = run_collection_many(ids, force)
    if inspect.isawaitable(result):
        asyncio.run(result)
    log.info("Recogida terminada")
    return 0


if __name__ == "__main__":
    sys.exit(main())
