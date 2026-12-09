"""Recoge las ofertas de todas las fuentes activas desde la consola o GitHub Actions.

Uso (en backend, con el entorno virtual activo):
    python -m app.collect_cli            # recoge lo que haya cambiado
    python -m app.collect_cli --force    # fuerza todas las fuentes
"""
import asyncio
import inspect
import logging
import sys

from . import config
from .database import Base, engine, SessionLocal
from .services.collector import run_collection_many, active_source_ids

log = logging.getLogger("collect_cli")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    error = config.provider_error()
    if error:
        log.error(error)
        return 1

    Base.metadata.create_all(bind=engine)
    force = "--force" in sys.argv

    with SessionLocal() as db:
        ids = active_source_ids(db)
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
