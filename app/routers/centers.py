from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Center, Offer, Source
from ..schemas import CenterCreate, CenterOut, CenterUpdate, SelectResult
from ..services.offerdata import when_filter
from ..services.remote import dispatch_collection, remote_enabled

router = APIRouter(prefix="/centers", tags=["Centros"])


def _out(db: Session, c: Center) -> CenterOut:
    now = db.scalar(select(func.count(Offer.id)).where(Offer.center_id == c.id, when_filter("now")))
    fut = db.scalar(select(func.count(Offer.id)).where(Offer.center_id == c.id, when_filter("future")))
    checked = [s.last_checked for s in c.sources if s.last_checked]
    return CenterOut(
        id=c.id, chain=c.chain, name=c.name, locality=c.locality,
        selected=c.selected is not False, sources=len(c.sources),
        offers_now=now or 0, offers_future=fut or 0,
        last_checked=max(checked) if checked else None,
    )


def _all(db: Session) -> list[CenterOut]:
    centers = db.scalars(select(Center).order_by(Center.chain, Center.name)).all()
    return [_out(db, c) for c in centers]


def _collect_if_stale(db: Session, centers: list[Center]) -> str | None:
    """Al marcar centros: si sus fuentes llevan tiempo sin consultarse, lanza la recogida."""
    limit = datetime.utcnow() - timedelta(hours=config.STALE_HOURS)
    ids = [
        s.id for c in centers for s in c.sources
        if s.active and s.kind != "search" and (s.last_checked is None or s.last_checked < limit)
    ]
    if not ids:
        return None
    if not remote_enabled():
        return "Hay fuentes sin consultar; se recogerán en la próxima recogida diaria."
    ok, msg = dispatch_collection(ids)
    if ok:
        for s in db.scalars(select(Source).where(Source.id.in_(ids))).all():
            s.last_status = "queued"
        db.commit()
    return msg


@router.get("", response_model=list[CenterOut])
def list_centers(db: Session = Depends(get_db)):
    return _all(db)


@router.post("", response_model=CenterOut, status_code=201)
def create_center(data: CenterCreate, db: Session = Depends(get_db)):
    c = Center(**data.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    return _out(db, c)


@router.patch("/{center_id}", response_model=SelectResult)
def update_center(center_id: int, data: CenterUpdate, db: Session = Depends(get_db)):
    c = db.get(Center, center_id)
    if not c:
        raise HTTPException(404, "Centro no encontrado")
    was_selected = c.selected is not False
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    db.commit()
    msg = _collect_if_stale(db, [c]) if (data.selected and not was_selected) else None
    return SelectResult(centers=_all(db), collection=msg)


@router.post("/select-all", response_model=SelectResult)
def select_all(db: Session = Depends(get_db)):
    centers = db.scalars(select(Center)).all()
    newly = [c for c in centers if c.selected is False]
    for c in centers:
        c.selected = True
    db.commit()
    return SelectResult(centers=_all(db), collection=_collect_if_stale(db, newly))


@router.post("/select-none", response_model=SelectResult)
def select_none(db: Session = Depends(get_db)):
    for c in db.scalars(select(Center)).all():
        c.selected = False
    db.commit()
    return SelectResult(centers=_all(db))


@router.delete("/{center_id}", status_code=204)
def delete_center(center_id: int, db: Session = Depends(get_db)):
    c = db.get(Center, center_id)
    if not c:
        raise HTTPException(404, "Centro no encontrado")
    for s in c.sources:
        s.center_id = None
    db.query(Offer).filter(Offer.center_id == center_id).update({Offer.center_id: None})
    db.delete(c)
    db.commit()


def ensure_centers(db: Session) -> None:
    """Crea un centro por cada cadena de las fuentes que aún no tienen centro (datos antiguos)."""
    orphans = db.scalars(select(Source).where(Source.center_id.is_(None))).all()
    if not orphans:
        return
    by_chain = {c.chain.lower(): c for c in db.scalars(select(Center)).all()}
    for s in orphans:
        c = by_chain.get(s.store.lower())
        if c is None:
            c = Center(chain=s.store, name=s.store, selected=True)
            db.add(c)
            db.flush()
            by_chain[s.store.lower()] = c
        s.center_id = c.id
        db.query(Offer).filter(Offer.source_id == s.id).update({Offer.center_id: c.id})
    db.commit()
