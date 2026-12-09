import logging
import os
import secrets

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .database import SessionLocal, ensure_schema
from .routers import basket, catalogs, centers, habituals, offers, purchases, remote, shopping, sources

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

ensure_schema()
with SessionLocal() as _db:
    centers.ensure_centers(_db)

API_KEY = os.getenv("API_KEY", "").strip()
# En la nube (Render) la recogida se hace desde GitHub Actions, no desde la API.
ENABLE_COLLECT_API = os.getenv("ENABLE_COLLECT_API", "1").strip().lower() in ("1", "true", "yes", "si")


def require_key(x_api_key: str | None = Header(default=None)):
    """Si hay API_KEY configurada, todas las rutas (salvo '/') exigen la cabecera X-API-Key."""
    if API_KEY and not secrets.compare_digest((x_api_key or "").encode(), API_KEY.encode()):
        raise HTTPException(status_code=401, detail="Clave de API no valida")


class UTF8JSONResponse(JSONResponse):
    """Indica charset=utf-8 para que PowerShell muestre bien los acentos."""
    media_type = "application/json; charset=utf-8"


app = FastAPI(title="COMPRANTE", default_response_class=UTF8JSONResponse)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

protegido = [Depends(require_key)]
app.include_router(centers.router, dependencies=protegido)
app.include_router(sources.router, dependencies=protegido)
app.include_router(catalogs.router, dependencies=protegido)
app.include_router(offers.router, dependencies=protegido)
app.include_router(habituals.router, dependencies=protegido)
app.include_router(shopping.router, dependencies=protegido)
app.include_router(basket.router, dependencies=protegido)
app.include_router(purchases.router, dependencies=protegido)
app.include_router(remote.router, dependencies=protegido)

if ENABLE_COLLECT_API:
    from .routers import collect
    app.include_router(collect.router, dependencies=protegido)


@app.get("/")
def root():
    return {"app": "COMPRANTE", "status": "ok", "version": "modulo-5.6"}
