from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from .. import config
from ..models import Catalog, Center, Offer
from ..services.collector import known_pdf, process_uploaded_pdf, upload_source
from ..schemas import CatalogHistoryOut

router = APIRouter(prefix="/catalogs", tags=["Historial de folletos"])


@router.get("", response_model=list[CatalogHistoryOut])
def history(source_id: int | None = None, status: str | None = None, db: Session = Depends(get_db)):
    """Todos los folletos tratados (activos, sustituidos y caducados), del más reciente al más antiguo."""
    stmt = select(Catalog).options(selectinload(Catalog.source)).order_by(Catalog.fetched_at.desc())
    if source_id is not None:
        stmt = stmt.where(Catalog.source_id == source_id)
    if status:
        stmt = stmt.where(Catalog.status == status)
    counts = dict(db.execute(
        select(Offer.catalog_id, func.count(Offer.id)).where(Offer.catalog_id.is_not(None)).group_by(Offer.catalog_id)
    ).all())
    result = []
    for c in db.scalars(stmt).all():
        out = CatalogHistoryOut.model_validate(c, from_attributes=True)
        out.status = c.status or "active"
        out.source_name = c.source.name if c.source else None
        out.offers_now = counts.get(c.id, 0)
        result.append(out)
    return result


class CatalogStatus(BaseModel):
    status: Literal["active", "ignored"]


@router.patch("/{catalog_id}", response_model=CatalogHistoryOut)
def set_status(catalog_id: int, data: CatalogStatus, db: Session = Depends(get_db)):
    """Marca un folleto como 'ignored' (no es útil: no se vuelve a analizar y se ocultan sus ofertas)
    o lo vuelve a activar."""
    c = db.get(Catalog, catalog_id)
    if not c:
        raise HTTPException(404, "Folleto no encontrado")
    c.status = data.status
    db.commit()
    db.refresh(c)
    out = CatalogHistoryOut.model_validate(c, from_attributes=True)
    out.source_name = c.source.name if c.source else None
    return out


@router.delete("/{catalog_id}", status_code=204)
def forget(catalog_id: int, db: Session = Depends(get_db)):
    """Olvida un folleto (y sus ofertas) para que se vuelva a analizar en la próxima recogida.

    Úsalo solo si el folleto se leyó mal.
    """
    c = db.get(Catalog, catalog_id)
    if not c:
        raise HTTPException(404, "Folleto no encontrado")
    db.delete(c)
    db.commit()


MAX_PDF_MB = 60


@router.post("/upload", status_code=202)
async def upload_pdf(
    background: BackgroundTasks,
    file: UploadFile = File(..., description="Folleto en PDF"),
    center_id: int = Form(..., description="Centro al que pertenece el folleto"),
    title: str | None = Form(None, description="Título (opcional)"),
    db: Session = Depends(get_db),
):
    """Sube un folleto PDF desde tu ordenador. Se analiza en segundo plano (unos minutos).

    Si ese PDF ya se trató antes, no se vuelve a analizar.
    """
    error = config.provider_error()
    if error:
        raise HTTPException(400, error)
    center = db.get(Center, center_id)
    if not center:
        raise HTTPException(404, "Centro no encontrado")
    pdf = await file.read()
    if len(pdf) > MAX_PDF_MB * 1024 * 1024:
        raise HTTPException(413, f"El PDF supera {MAX_PDF_MB} MB.")
    if pdf[:4] != b"%PDF":
        raise HTTPException(422, "El fichero no es un PDF.")
    known = known_pdf(db, pdf)
    if known:
        return {"status": "known", "catalog_id": known.id,
                "message": f"Ese folleto ya se trató el {known.fetched_at:%d/%m/%Y} ({known.offers_found or 0} ofertas)."}
    src = upload_source(db, center)
    name = file.filename or "folleto.pdf"
    background.add_task(process_uploaded_pdf, src.id, pdf, name, (title or f"{center.chain} · {name}")[:180])
    return {"status": "queued", "source_id": src.id,
            "message": f"Analizando {name} para {center.name}. Consulta el resultado en /sources o /catalogs."}
