import logging
import os

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from . import config  # noqa: F401  (carga backend/.env antes de leer DATABASE_URL)

log = logging.getLogger("comprante.db")


def _database_url() -> str:
    """SQLite en local; PostgreSQL (Neon) si existe la variable DATABASE_URL."""
    url = os.getenv("DATABASE_URL", "").strip()
    return url or "sqlite:///./comprante.db"


DATABASE_URL = _database_url()


def _crear_engine():
    if DATABASE_URL.startswith("sqlite"):
        return create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

    # PostgreSQL con pg8000 (Python puro, no lo bloquea Windows).
    # Se descartan los parametros de la cadena de Neon (sslmode, channel_binding...)
    # porque pg8000 no los admite; el SSL se activa con ssl_context.
    url = make_url(DATABASE_URL)
    usar_ssl = url.query.get("sslmode", "require") != "disable"
    url = url.set(drivername="postgresql+pg8000", query={})
    return create_engine(
        url,
        connect_args={"ssl_context": True} if usar_ssl else {},
        pool_pre_ping=True,
        pool_recycle=300,
    )


engine = _crear_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema() -> None:
    """Crea las tablas nuevas y añade las columnas nuevas a las tablas que ya existían.

    Así no hay que borrar la base de datos de Neon al actualizar.
    """
    from . import models  # noqa: F401  (registra los modelos)

    Base.metadata.create_all(bind=engine)
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                ddl = col.type.compile(dialect=engine.dialect)
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'))
                log.info("Añadida columna %s.%s", table.name, col.name)
