from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, or_, and_, func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Offer, Habitual
from ..schemas import OfferOut, CompareGroup, CompareItem
from ..services.matching import significant_tokens, matches
from ..services.text import normalize

router = APIRouter(prefix="/offers", tags=["Ofertas"])


def _base_query(q, store, category, only_valid, max_unit_price):
    stmt = select(Offer)
    if q:
        for word in normalize(q).split():
            stmt = stmt.where(Offer.product_key.contains(word))
    if store:
        stmt = stmt.where(func.lower(Offer.store) == store.lower())
    if category:
        stmt = stmt.where(func.lower(Offer.category) == category.lower())
    if only_valid:
        today = date.today()
        stmt = stmt.where(or_(Offer.valid_to.is_(None), Offer.valid_to >= today))
    if max_unit_price is not None:
        stmt = stmt.where(Offer.unit_price <= max_unit_price)
    return stmt


def _all_tokens(tokens: list[str]):
    return and_(*[Offer.product_key.contains(t) for t in tokens])


@router.get("", response_model=list[OfferOut])
def list_offers(
    q: str | None = None,
    store: str | None = None,
    category: str | None = None,
    only_valid: bool = True,
    max_unit_price: float | None = None,
    hide_discarded: bool = Query(True, description="Oculta lo que marcaste como 'descartado' en compras habituales"),
    only_interested: bool = Query(False, description="Muestra solo lo que marcaste como 'me interesa'"),
    sort: str = Query("unit_price", pattern="^(unit_price|price|store|name)$"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    habituals = db.scalars(select(Habitual)).all()
    discarded = [significant_tokens(h.product_key) for h in habituals if h.status == "discarded"]
    interested = [significant_tokens(h.product_key) for h in habituals if h.status == "interested"]
    discarded = [t for t in discarded if t]
    interested = [t for t in interested if t]

    stmt = _base_query(q, store, category, only_valid, max_unit_price)
    if hide_discarded:
        for tokens in discarded:
            stmt = stmt.where(~_all_tokens(tokens))
    if only_interested:
        stmt = stmt.where(or_(*[_all_tokens(t) for t in interested])) if interested else stmt.where(False)

    order = {
        "unit_price": (Offer.unit_price.is_(None), Offer.unit_price),
        "price": (Offer.price,),
        "store": (Offer.store, Offer.product_name),
        "name": (Offer.product_name,),
    }[sort]
    rows = db.scalars(stmt.order_by(*order).limit(limit).offset(offset)).all()

    result = []
    for o in rows:
        item = OfferOut.model_validate(o)
        if any(matches(o.product_key, t) for t in interested):
            item.interest = "interested"
        result.append(item)
    return result


@router.get("/stores", response_model=list[dict])
def list_stores(db: Session = Depends(get_db)):
    rows = db.execute(select(Offer.store, func.count(Offer.id)).group_by(Offer.store)).all()
    return [{"store": s, "offers": n} for s, n in rows]


@router.get("/categories", response_model=list[dict])
def list_categories(db: Session = Depends(get_db)):
    rows = db.execute(
        select(Offer.category, func.count(Offer.id)).where(Offer.category.is_not(None)).group_by(Offer.category)
    ).all()
    return [{"category": c, "offers": n} for c, n in rows]


@router.get("/compare", response_model=list[CompareGroup])
def compare(
    q: str = Query(..., min_length=2, description="Producto a comparar, ej. 'leche entera'"),
    only_valid: bool = True,
    db: Session = Depends(get_db),
):
    """Compara un producto entre tiendas por precio unitario (€/kg, €/l o €/ud)."""
    offers = db.scalars(_base_query(q, None, None, only_valid, None)).all()
    by_unit: dict[str | None, list[Offer]] = defaultdict(list)
    for o in offers:
        by_unit[o.unit_label].append(o)

    groups: list[CompareGroup] = []
    for label, items in by_unit.items():
        if label:
            items.sort(key=lambda o: o.unit_price)
            best_price = items[0].unit_price
        else:
            items.sort(key=lambda o: o.price)
            best_price = None
        out = []
        for o in items:
            item = CompareItem.model_validate(o)
            if best_price:
                item.vs_best_pct = round((o.unit_price / best_price - 1) * 100, 1)
            out.append(item)
        groups.append(CompareGroup(unit_label=label, best=out[0], offers=out))
    groups.sort(key=lambda g: (g.unit_label is None, -len(g.offers)))
    return groups
