from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import BasketItem, Center, Offer, Purchase, PurchaseItem, ShoppingItem
from ..schemas import (BasketAdd, BasketItemOut, BasketLine, BasketPlan, BasketUpdate, CenterBasket,
                       IdList, PurchaseOut)
from ..services.basket_logic import candidates, line_cost
from ..services.offerdata import group_key_for, offer_group, selected_center_ids, to_out, when_filter
from ..services.text import normalize

router = APIRouter(prefix="/basket", tags=["Cesta"])


def _item_out(item: BasketItem, offers_by_id: dict[int, Offer] | None = None) -> BasketItemOut:
    out = BasketItemOut.model_validate(item)
    o = (offers_by_id or {}).get(item.offer_id) if item.offer_id else None
    if o is not None:
        out.image_path = f"/offers/{o.id}/image" if o.has_thumb else o.image_url
    return out


def _add(db: Session, name: str, quantity: float, group_key: str | None = None,
         offer_id: int | None = None, shopping_item_id: int | None = None) -> BasketItem:
    key = normalize(name)
    if not key:
        raise HTTPException(422, "Escribe el nombre del producto.")
    gkey = group_key or group_key_for(None, key)
    # Si ya está en la cesta, se suma la cantidad
    existing = db.scalar(select(BasketItem).where(BasketItem.group_key == gkey))
    if existing:
        existing.quantity += quantity
        if offer_id:
            existing.offer_id = offer_id
        db.commit()
        db.refresh(existing)
        return existing
    item = BasketItem(name=name.strip(), product_key=key, group_key=gkey, quantity=quantity,
                      offer_id=offer_id, shopping_item_id=shopping_item_id)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.get("", response_model=list[BasketItemOut])
def list_basket(db: Session = Depends(get_db)):
    items = db.scalars(select(BasketItem).order_by(BasketItem.id)).all()
    ids = [i.offer_id for i in items if i.offer_id]
    offers = {o.id: o for o in db.scalars(select(Offer).where(Offer.id.in_(ids))).all()} if ids else {}
    return [_item_out(i, offers) for i in items]


@router.post("", response_model=BasketItemOut, status_code=201)
def add_by_name(data: BasketAdd, db: Session = Depends(get_db)):
    return _item_out(_add(db, data.name, data.quantity))


@router.post("/from-offer/{offer_id}", response_model=BasketItemOut, status_code=201)
def add_from_offer(offer_id: int, quantity: float | None = None, db: Session = Depends(get_db)):
    """Desde Ofertas. Si no indicas cantidad, se ponen las unidades que pide la promo (ej. 3 en un 3x2)."""
    o = db.get(Offer, offer_id)
    if not o:
        raise HTTPException(404, "Oferta no encontrada")
    name = (o.generic_name or o.product_name).strip()
    name = name[:1].upper() + name[1:]
    qty = quantity if quantity else float(o.promo_buy or 1)
    item = _add(db, name, qty, offer_group(o), offer_id=o.id)
    return _item_out(item, {o.id: o})


@router.post("/from-shopping/{shopping_item_id}", response_model=BasketItemOut, status_code=201)
def add_from_list(shopping_item_id: int, db: Session = Depends(get_db)):
    """Copia un artículo de Mi lista a la Cesta (sigue en Mi lista)."""
    s = db.get(ShoppingItem, shopping_item_id)
    if not s:
        raise HTTPException(404, "Artículo no encontrado")
    return _item_out(_add(db, s.name, s.quantity, s.group_key, shopping_item_id=s.id))


@router.post("/from-shopping-selected", response_model=list[BasketItemOut], status_code=201)
def add_selected_from_list(data: IdList, db: Session = Depends(get_db)):
    """Botón 'Pasar a comprar' de Mi lista: copia los artículos seleccionados a la Cesta (siguen en Mi lista)."""
    items = db.scalars(select(ShoppingItem).where(ShoppingItem.id.in_(data.ids or [-1]))).all()
    return [_item_out(_add(db, s.name, s.quantity, s.group_key, shopping_item_id=s.id)) for s in items]


@router.post("/from-shopping", response_model=list[BasketItemOut], status_code=201)
def add_all_from_list(db: Session = Depends(get_db)):
    """Copia todo lo pendiente de Mi lista a la Cesta."""
    items = db.scalars(select(ShoppingItem).where(ShoppingItem.checked.is_(False))).all()
    return [_item_out(_add(db, s.name, s.quantity, s.group_key, shopping_item_id=s.id)) for s in items]


@router.patch("/{item_id}", response_model=BasketItemOut)
def update_item(item_id: int, data: BasketUpdate, db: Session = Depends(get_db)):
    item = db.get(BasketItem, item_id)
    if not item:
        raise HTTPException(404, "Artículo no encontrado")
    if data.quantity is not None:
        if data.quantity <= 0:
            raise HTTPException(422, "La cantidad debe ser mayor que 0 (para quitarlo, bórralo).")
        item.quantity = data.quantity
    if data.name:
        item.name, item.product_key = data.name.strip(), normalize(data.name)
    db.commit()
    db.refresh(item)
    return _item_out(item)


@router.delete("/{item_id}", status_code=204)
def delete_item(item_id: int, db: Session = Depends(get_db)):
    item = db.get(BasketItem, item_id)
    if not item:
        raise HTTPException(404, "Artículo no encontrado")
    db.delete(item)
    db.commit()


@router.delete("", status_code=204)
def clear_basket(db: Session = Depends(get_db)):
    """Botón LIMPIAR."""
    db.query(BasketItem).delete()
    db.commit()


@router.get("/plan", response_model=BasketPlan)
def plan(db: Session = Depends(get_db)):
    """Coste total de la cesta en cada centro marcado y recomendación del más barato.

    Se ordena por: más artículos encontrados y, a igualdad, menor coste.
    """
    return compute_plan(db)


@router.post("/checkout", response_model=PurchaseOut, status_code=201)
def checkout(center_id: int | None = None, keep_basket: bool = False, db: Session = Depends(get_db)):
    """'Compra hecha': guarda la cesta en el historial (con el centro elegido o el recomendado) y la vacía."""
    items = db.scalars(select(BasketItem).order_by(BasketItem.id)).all()
    if not items:
        raise HTTPException(422, "La cesta está vacía.")
    p = compute_plan(db)
    chosen = next((c for c in p.centers if c.center_id == center_id), None) if center_id else None
    chosen = chosen or next((c for c in p.centers if c.recommended), None)
    lines = {ln.basket_item_id: ln for ln in (chosen.lines if chosen else [])}
    purchase = Purchase(center_id=chosen.center_id if chosen else None,
                        center_name=chosen.center_name if chosen else None,
                        total=chosen.total if chosen else None)
    for it in items:
        ln = lines.get(it.id)
        purchase.items.append(PurchaseItem(
            name=it.name, product_key=it.product_key, group_key=it.group_key, quantity=it.quantity,
            cost=ln.cost if ln and ln.offer else None,
            product_name=ln.offer.product_name if ln and ln.offer else None,
        ))
    db.add(purchase)
    if not keep_basket:
        db.query(BasketItem).delete()
    db.commit()
    db.refresh(purchase)
    return purchase


def compute_plan(db: Session) -> BasketPlan:
    items = db.scalars(select(BasketItem).order_by(BasketItem.id)).all()
    center_ids = selected_center_ids(db)
    centers = db.scalars(select(Center).where(Center.id.in_(center_ids))).all() if center_ids else []
    offers = db.scalars(
        select(Offer).options(selectinload(Offer.catalog), selectinload(Offer.center), selectinload(Offer.source))
        .where(when_filter("now"), Offer.center_id.in_(center_ids or [-1]))
    ).all()
    by_center: dict[int, list[Offer]] = defaultdict(list)
    by_id: dict[int, Offer] = {}
    for o in offers:
        by_center[o.center_id].append(o)
        by_id[o.id] = o

    today = date.today()
    plans: list[CenterBasket] = []
    for c in centers:
        lines, missing, total = [], [], 0.0
        pool = by_center.get(c.id, [])
        for it in items:
            chosen = by_id.get(it.offer_id) if it.offer_id else None
            if chosen is None or chosen.center_id != c.id:
                found = candidates(it.group_key, it.product_key, pool)
                chosen = found[0] if found else None
            if chosen is None:
                missing.append(it.name)
                lines.append(BasketLine(basket_item_id=it.id, name=it.name, quantity=it.quantity,
                                        offer=None, units_to_buy=it.quantity, cost=0))
                continue
            units, cost, tip = line_cost(chosen, it.quantity)
            total += cost
            lines.append(BasketLine(basket_item_id=it.id, name=it.name, quantity=it.quantity,
                                    offer=to_out(chosen, today), units_to_buy=units, cost=cost, tip=tip))
        plans.append(CenterBasket(center_id=c.id, center_name=c.name, chain=c.chain,
                                  total=round(total, 2), found=len(items) - len(missing),
                                  missing=missing, lines=lines))

    plans.sort(key=lambda p: (-p.found, p.total))
    recommended = plans[0].center_id if plans and plans[0].found > 0 else None
    if recommended:
        plans[0].recommended = True
    ids = [i.offer_id for i in items if i.offer_id]
    offer_map = {o.id: o for o in db.scalars(select(Offer).where(Offer.id.in_(ids))).all()} if ids else {}
    return BasketPlan(items=[_item_out(i, offer_map) for i in items], centers=plans,
                      recommended_center_id=recommended)
