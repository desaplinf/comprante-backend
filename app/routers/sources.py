from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import Center, Offer, Source
from ..schemas import SourceCreate, SourceUpdate, SourceOut
from .centers import ensure_centers

router = APIRouter(prefix="/sources", tags=["Fuentes"])


def _check(kind: str | None, url: str | None) -> None:
    if kind == "search" and url is not None and "{q}" not in url:
        raise HTTPException(422, "La URL del buscador debe contener {q} donde va el artículo, "
                                 "ej. https://www.tienda.es/buscar?q={q}")


@router.get("", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    stmt = select(Source).options(selectinload(Source.catalogs), selectinload(Source.offers))
    return db.scalars(stmt.order_by(Source.store, Source.name)).all()


@router.post("", response_model=SourceOut, status_code=201)
def create_source(data: SourceCreate, db: Session = Depends(get_db)):
    _check(data.kind, data.url)
    if data.center_id is not None and not db.get(Center, data.center_id):
        raise HTTPException(404, "Centro no encontrado")
    source = Source(**data.model_dump())
    db.add(source)
    db.commit()
    ensure_centers(db)  # si no indicas centro, se asigna al de su cadena
    db.refresh(source)
    return source


@router.patch("/{source_id}", response_model=SourceOut)
def update_source(source_id: int, data: SourceUpdate, db: Session = Depends(get_db)):
    source = db.get(Source, source_id)
    if not source:
        raise HTTPException(404, "Fuente no encontrada")
    changes = data.model_dump(exclude_unset=True)
    _check(changes.get("kind", source.kind), changes.get("url", source.url))
    for key, value in changes.items():
        setattr(source, key, value)
    if "center_id" in changes:
        db.query(Offer).filter(Offer.source_id == source.id).update({Offer.center_id: source.center_id})
    db.commit()
    db.refresh(source)
    return source


@router.delete("/{source_id}", status_code=204)
def delete_source(source_id: int, db: Session = Depends(get_db)):
    source = db.get(Source, source_id)
    if not source:
        raise HTTPException(404, "Fuente no encontrada")
    db.delete(source)
    db.commit()
