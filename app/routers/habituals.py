from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Habitual, Offer
from ..schemas import HabitualCreate, HabitualUpdate, HabitualFromOffer, HabitualOut
from ..services.matching import significant_tokens
from ..services.text import normalize

router = APIRouter(prefix="/habituals", tags=["Compras habituales"])


def _key_or_422(name: str) -> str:
    key = normalize(name)
    if not significant_tokens(key):
        raise HTTPException(422, "El nombre es demasiado corto o genérico.")
    return key


def _upsert(db: Session, name: str, status: str) -> Habitual:
    key = _key_or_422(name)
    habitual = db.scalar(select(Habitual).where(Habitual.product_key == key))
    if habitual:
        habitual.status, habitual.name = status, name.strip()
    else:
        habitual = Habitual(name=name.strip(), product_key=key, status=status)
        db.add(habitual)
    db.commit()
    db.refresh(habitual)
    return habitual


@router.get("", response_model=list[HabitualOut])
def list_habituals(status: Literal["interested", "discarded"] | None = None, db: Session = Depends(get_db)):
    stmt = select(Habitual).order_by(Habitual.name)
    if status:
        stmt = stmt.where(Habitual.status == status)
    return db.scalars(stmt).all()


@router.post("", response_model=HabitualOut, status_code=201)
def create_habitual(data: HabitualCreate, db: Session = Depends(get_db)):
    """Marca un producto como 'interested' o 'discarded'. Si ya existe, actualiza su estado."""
    return _upsert(db, data.name, data.status)


@router.post("/from-offer/{offer_id}", response_model=HabitualOut, status_code=201)
def habitual_from_offer(offer_id: int, data: HabitualFromOffer, db: Session = Depends(get_db)):
    """Atajo para la app: marca como interesa/descartar a partir de una oferta que estás viendo."""
    offer = db.get(Offer, offer_id)
    if not offer:
        raise HTTPException(404, "Oferta no encontrada")
    return _upsert(db, data.name or offer.product_name, data.status)


@router.patch("/{habitual_id}", response_model=HabitualOut)
def update_habitual(habitual_id: int, data: HabitualUpdate, db: Session = Depends(get_db)):
    habitual = db.get(Habitual, habitual_id)
    if not habitual:
        raise HTTPException(404, "No encontrado")
    if data.name is not None:
        key = _key_or_422(data.name)
        clash = db.scalar(select(Habitual).where(Habitual.product_key == key, Habitual.id != habitual_id))
        if clash:
            raise HTTPException(409, "Ya existe otro producto habitual con ese nombre.")
        habitual.name, habitual.product_key = data.name.strip(), key
    if data.status is not None:
        habitual.status = data.status
    db.commit()
    db.refresh(habitual)
    return habitual


@router.delete("/{habitual_id}", status_code=204)
def delete_habitual(habitual_id: int, db: Session = Depends(get_db)):
    habitual = db.get(Habitual, habitual_id)
    if not habitual:
        raise HTTPException(404, "No encontrado")
    db.delete(habitual)
    db.commit()
