from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, or_
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import ShoppingItem, Offer
from ..schemas import (
    ShoppingItemCreate, ShoppingItemUpdate, ShoppingItemOut,
    ShoppingPlan, ShoppingRow, StoreTotal, CompareItem,
)
from ..services.matching import significant_tokens, rank_offers
from ..services.text import normalize

router = APIRouter(prefix="/shopping", tags=["Lista de la compra"])


@router.get("", response_model=list[ShoppingItemOut])
def list_items(db: Session = Depends(get_db)):
    """Tu lista: primero lo pendiente, después lo ya marcado como comprado."""
    return db.scalars(select(ShoppingItem).order_by(ShoppingItem.checked, ShoppingItem.id)).all()


@router.post("", response_model=ShoppingItemOut, status_code=201)
def add_item(data: ShoppingItemCreate, db: Session = Depends(get_db)):
    key = normalize(data.name)
    if not key:
        raise HTTPException(422, "Escribe el nombre del producto.")
    item = ShoppingItem(name=data.name.strip(), product_key=key, quantity=data.quantity, note=data.note)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.delete("/checked", status_code=204)
def clear_checked(db: Session = Depends(get_db)):
    """Borra de la lista todo lo que ya está marcado como comprado."""
    db.query(ShoppingItem).filter(ShoppingItem.checked.is_(True)).delete()
    db.commit()


@router.get("/plan", response_model=ShoppingPlan)
def plan(per_item: int = Query(3, ge=1, le=10, description="Cuántas alternativas mostrar por artículo"),
         db: Session = Depends(get_db)):
    """Pantalla 3: para cada artículo pendiente de tu lista, las ofertas encontradas y la más barata."""
    items = db.scalars(
        select(ShoppingItem).where(ShoppingItem.checked.is_(False)).order_by(ShoppingItem.id)
    ).all()
    today = date.today()
    still_valid = or_(Offer.valid_to.is_(None), Offer.valid_to >= today)

    rows: list[ShoppingRow] = []
    without: list[ShoppingItem] = []
    totals: dict[str, list] = defaultdict(lambda: [0, 0.0])

    for item in items:
        tokens = significant_tokens(item.product_key)
        offers = []
        if tokens:
            stmt = select(Offer).where(still_valid, *[Offer.product_key.contains(t) for t in tokens])
            offers = rank_offers(list(db.scalars(stmt).all()))
        if not offers:
            without.append(item)
            continue

        best = offers[0]
        shown = []
        for o in offers[: per_item + 1]:
            ci = CompareItem.model_validate(o)
            if best.unit_price and o.unit_label == best.unit_label and o.unit_price:
                ci.vs_best_pct = round((o.unit_price / best.unit_price - 1) * 100, 1)
            shown.append(ci)
        rows.append(ShoppingRow(
            item=ShoppingItemOut.model_validate(item),
            best=shown[0],
            alternatives=shown[1:],
        ))
        totals[best.store][0] += 1
        totals[best.store][1] += best.price * item.quantity

    by_store = sorted(
        (StoreTotal(store=s, items=n, total=round(t, 2)) for s, (n, t) in totals.items()),
        key=lambda x: -x.total,
    )
    return ShoppingPlan(
        rows=rows,
        without_offers=[ShoppingItemOut.model_validate(i) for i in without],
        by_store=by_store,
        total=round(sum(s.total for s in by_store), 2),
    )


@router.patch("/{item_id}", response_model=ShoppingItemOut)
def update_item(item_id: int, data: ShoppingItemUpdate, db: Session = Depends(get_db)):
    item = db.get(ShoppingItem, item_id)
    if not item:
        raise HTTPException(404, "Artículo no encontrado")
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"]:
        item.name, item.product_key = changes["name"].strip(), normalize(changes["name"])
    for field in ("quantity", "note", "checked"):
        if field in changes:
            setattr(item, field, changes[field])
    db.commit()
    db.refresh(item)
    return item


@router.delete("/{item_id}", status_code=204)
def delete_item(item_id: int, db: Session = Depends(get_db)):
    item = db.get(ShoppingItem, item_id)
    if not item:
        raise HTTPException(404, "Artículo no encontrado")
    db.delete(item)
    db.commit()
