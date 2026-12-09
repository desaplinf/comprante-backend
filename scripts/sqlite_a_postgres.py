"""Copia los datos de comprante.db (SQLite local) a la base PostgreSQL de la nube.

Uso (PowerShell, en la carpeta backend, con el entorno virtual activo):
    $env:DATABASE_URL = "postgresql://...(cadena de Neon)..."
    python scripts/sqlite_a_postgres.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, func, select, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app import models  # noqa: E402
from app.database import Base, DATABASE_URL, engine as destino  # noqa: E402

if DATABASE_URL.startswith("sqlite"):
    sys.exit("Define primero $env:DATABASE_URL con la cadena de conexion de Neon.")

origen = create_engine("sqlite:///./comprante.db")
Base.metadata.create_all(destino)

# Orden por claves foraneas: primero las fuentes, despues sus ofertas
tablas = [models.Source, models.Offer, models.Habitual, models.ShoppingItem]

with Session(origen) as src, Session(destino) as dst:
    for modelo in tablas:
        nombre = modelo.__table__.name
        if dst.scalar(select(func.count()).select_from(modelo)):
            print(f"{nombre}: ya tiene datos en la nube, se omite")
            continue
        filas = src.scalars(select(modelo)).all()
        columnas = [c.key for c in modelo.__table__.columns]
        if filas:
            dst.execute(modelo.__table__.insert(), [{c: getattr(f, c) for c in columnas} for f in filas])
            dst.commit()
        print(f"{nombre}: {len(filas)} filas copiadas")

    # Ajusta los contadores de id para que los nuevos registros no choquen con los copiados
    for modelo in tablas:
        t = modelo.__table__.name
        dst.execute(text(
            f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), COALESCE((SELECT MAX(id) FROM {t}), 1))"
        ))
    dst.commit()

print("Listo.")
