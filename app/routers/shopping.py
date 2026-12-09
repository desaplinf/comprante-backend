from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import ShoppingItem, Offer
from ..schemas import (
    ShoppingBulk, ShoppingItemCreate, ShoppingItemUpdate, ShoppingItemOut,
    ShoppingPlan, ShoppingRow, StoreTotal, CompareItem,
)
from ..services.basket_logic import candidates
from ..services.offerdata import group_key_for, offer_group, selected_center_ids, sort_value, to_out, when_filter
from ..services.text import normalize

router = APIRouter(prefix="/shopping", tags=["Mi lista"])


def _offers_now(db: Session) -> list[Offer]:
    stmt = select(Offer).options(
        selectinload(Offer.catalog), selectinload(Offer.center), selectinload(Offer.source)
    ).where(when_filter("now"), Offer.center_id.in_(selected_center_ids(db)))
    return list(db.scalars(stmt).all())


def _out(item: ShoppingItem, offers: list[Offer] | None = None, today: date | None = None) -> ShoppingItemOut:
    out = ShoppingItemOut.model_validate(item)
    if offers:
        found = candidates(item.group_key, item.product_key, offers)
        if found:
            out.best = to_out(found[0], today)
    return out


@router.get("", response_model=list[ShoppingItemOut])
def list_items(with_offers: bool = True, db: Session = Depends(get_db)):
    """Mi lista (pendiente primero). Con with_offers=true incluye la mejor oferta actual de cada artículo."""
    items = db.scalars(select(ShoppingItem).order_by(ShoppingItem.checked, ShoppingItem.id)).all()
    offers = _offers_now(db) if with_offers else None
    today = date.today()
    return [_out(i, offers, today) for i in items]


@router.post("", response_model=ShoppingItemOut, status_code=201)
def add_item(data: ShoppingItemCreate, db: Session = Depends(get_db)):
    key = normalize(data.name)
    if not key:
        raise HTTPException(422, "Escribe el nombre del producto.")
    item = ShoppingItem(name=data.name.strip(), product_key=key, group_key=group_key_for(None, key),
                        quantity=data.quantity, note=data.note)
    db.add(item)
    db.commit()
    db.refresh(item)
    return _out(item)


@router.post("/bulk", response_model=list[ShoppingItemOut], status_code=201)
def add_bulk(data: ShoppingBulk, db: Session = Depends(get_db)):
    """Añade varias líneas (p. ej. 'Añadir últimas compras'). No duplica lo que ya está pendiente."""
    pending = {i.group_key or group_key_for(None, i.product_key): i
               for i in db.scalars(select(ShoppingItem).where(ShoppingItem.checked.is_(False))).all()}
    result = []
    for d in data.items:
        key = normalize(d.name)
        if not key:
            continue
        gkey = group_key_for(None, key)
        item = pending.get(gkey)
        if item is None:
            item = ShoppingItem(name=d.name.strip(), product_key=key, group_key=gkey,
                                quantity=d.quantity, note=d.note)
            db.add(item)
            pending[gkey] = item
        result.append(item)
    db.commit()
    for item in result:
        db.refresh(item)
    return [_out(i) for i in result]


@router.post("/from-offer/{offer_id}", response_model=ShoppingItemOut, status_code=201)
def add_from_offer(offer_id: int, quantity: float = 1, db: Session = Depends(get_db)):
    """Desde Ofertas: añade el artículo (nombre genérico) a Mi lista. Si ya está, no lo duplica."""
    o = db.get(Offer, offer_id)
    if not o:
        raise HTTPException(404, "Oferta no encontrada")
    name = (o.generic_name or o.product_name).strip()
    name = name[:1].upper() + name[1:]
    gkey = offer_group(o)
    existing = db.scalar(select(ShoppingItem).where(ShoppingItem.group_key == gkey, ShoppingItem.checked.is_(False)))
    if existing:
        return _out(existing)
    item = ShoppingItem(name=name, product_key=normalize(name), group_key=gkey, quantity=quantity)
    db.add(item)
    db.commit()
    db.refresh(item)
    return _out(item)


@router.delete("/checked", status_code=204)
def clear_checked(db: Session = Depends(get_db)):
    """Borra de la lista todo lo que ya está marcado como comprado."""
    db.query(ShoppingItem).filter(ShoppingItem.checked.is_(True)).delete()
    db.commit()


@router.delete("", status_code=204)
def clear_all(db: Session = Depends(get_db)):
    """Borra toda Mi lista."""
    db.query(ShoppingItem).delete()
    db.commit()


@router.get("/plan", response_model=ShoppingPlan)
def plan(per_item: int = Query(3, ge=1, le=10), db: Session = Depends(get_db)):
    """Para cada artículo pendiente, las ofertas encontradas en tus centros y la más barata."""
    items = db.scalars(select(ShoppingItem).where(ShoppingItem.checked.is_(False)).order_by(ShoppingItem.id)).all()
    offers = _offers_now(db)
    today = date.today()
    rows, without = [], []
    totals: dict[str, list] = defaultdict(lambda: [0, 0.0])
    for item in items:
        found = candidates(item.group_key, item.product_key, offers)
        if not found:
            without.append(_out(item))
            continue
        best = found[0]
        best_val = sort_value(best)[1]
        shown = []
        for o in found[: per_item + 1]:
            ci = CompareItem(**to_out(o, today).model_dump())
            if best_val and sort_value(o)[0] == sort_value(best)[0] and o.unit_label == best.unit_label:
                ci.vs_best_pct = round((sort_value(o)[1] / best_val - 1) * 100, 1)
            shown.append(ci)
        rows.append(ShoppingRow(item=_out(item), best=shown[0], alternatives=shown[1:]))
        name = best.center.name if best.center else best.store
        totals[name][0] += 1
        totals[name][1] += (best.effective_price or best.price) * item.quantity
    by_store = sorted((StoreTotal(store=s, items=n, total=round(t, 2)) for s, (n, t) in totals.items()),
                      key=lambda x: -x.total)
    return ShoppingPlan(rows=rows, without_offers=without, by_store=by_store,
                        total=round(sum(s.total for s in by_store), 2))


@router.patch("/{item_id}", response_model=ShoppingItemOut)
def update_item(item_id: int, data: ShoppingItemUpdate, db: Session = Depends(get_db)):
    item = db.get(ShoppingItem, item_id)
    if not item:
        raise HTTPException(404, "Artículo no encontrado")
    changes = data.model_dump(exclude_unset=True)
    if changes.get("name"):
        key = normalize(changes["name"])
        item.name, item.product_key, item.group_key = changes["name"].strip(), key, group_key_for(None, key)
    for field in ("quantity", "note", "checked"):
        if field in changes:
            setattr(item, field, changes[field])
    db.commit()
    db.refresh(item)
    return _out(item)


@router.delete("/{item_id}", status_code=204)
def delete_item(item_id: int, db: Session = Depends(get_db)):
    item = db.get(ShoppingItem, item_id)
    if not item:
        raise HTTPException(404, "Artículo no encontrado")
    db.delete(item)
    db.commit()
