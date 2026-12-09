from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import Catalog, Offer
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
