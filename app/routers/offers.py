from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select, or_, and_, func
from sqlalchemy.orm import Session, selectinload, undefer

from ..database import get_db
from ..models import Offer, Habitual
from ..schemas import OfferOut, CompareGroup, CompareItem, OfferGroup
from ..services.matching import significant_tokens, matches
from ..services.offerdata import offer_group, selected_center_ids, sort_value, to_out, when_filter
from ..services.text import normalize

router = APIRouter(prefix="/offers", tags=["Ofertas"])

When = Query("now", pattern="^(now|future|all)$",
             description="now = vigentes hoy · future = catálogos futuros · all = ambas")


def _load():
    return select(Offer).options(
        selectinload(Offer.catalog), selectinload(Offer.center), selectinload(Offer.source)
    )


def _base_query(db, q, store, category, when, only_selected, max_unit_price=None, center_id=None):
    stmt = _load().where(when_filter(when))
    if q:
        for word in normalize(q).split():
            stmt = stmt.where(Offer.product_key.contains(word))
    if store:
        stmt = stmt.where(func.lower(Offer.store) == store.lower())
    if category:
        stmt = stmt.where(func.lower(Offer.category) == category.lower())
    if center_id is not None:
        stmt = stmt.where(Offer.center_id == center_id)
    elif only_selected:
        stmt = stmt.where(Offer.center_id.in_(selected_center_ids(db)))
    if max_unit_price is not None:
        stmt = stmt.where(Offer.unit_price <= max_unit_price)
    return stmt


def _all_tokens(tokens: list[str]):
    return and_(*[Offer.product_key.contains(t) for t in tokens])


def _habituals(db):
    habituals = db.scalars(select(Habitual)).all()
    discarded = [t for t in (significant_tokens(h.product_key) for h in habituals if h.status == "discarded") if t]
    interested = [t for t in (significant_tokens(h.product_key) for h in habituals if h.status == "interested") if t]
    return discarded, interested


def _filtered(db, q, store, category, when, only_selected, hide_discarded, only_interested,
              max_unit_price=None, center_id=None):
    discarded, interested = _habituals(db)
    stmt = _base_query(db, q, store, category, when, only_selected, max_unit_price, center_id)
    if hide_discarded:
        for tokens in discarded:
            stmt = stmt.where(~_all_tokens(tokens))
    if only_interested:
        stmt = stmt.where(or_(*[_all_tokens(t) for t in interested])) if interested else stmt.where(False)
    return stmt, interested


@router.get("", response_model=list[OfferOut])
def list_offers(
    q: str | None = None,
    store: str | None = None,
    category: str | None = None,
    center_id: int | None = None,
    when: str = When,
    only_selected: bool = Query(True, description="Solo centros marcados"),
    max_unit_price: float | None = None,
    hide_discarded: bool = True,
    only_interested: bool = False,
    sort: str = Query("unit_price", pattern="^(unit_price|price|store|name)$"),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt, interested = _filtered(db, q, store, category, when, only_selected, hide_discarded,
                                 only_interested, max_unit_price, center_id)
    order = {
        "unit_price": (Offer.effective_unit_price.is_(None), Offer.effective_unit_price, Offer.effective_price),
        "price": (Offer.effective_price,),
        "store": (Offer.store, Offer.product_name),
        "name": (Offer.product_name,),
    }[sort]
    rows = db.scalars(stmt.order_by(*order).limit(limit).offset(offset)).all()
    today = date.today()
    result = []
    for o in rows:
        item = to_out(o, today)
        if any(matches(o.product_key, t) for t in interested):
            item.interest = "interested"
        result.append(item)
    return result


@router.get("/grouped", response_model=list[OfferGroup])
def grouped(
    q: str | None = None,
    category: str | None = None,
    when: str = When,
    hide_discarded: bool = True,
    only_interested: bool = False,
    db: Session = Depends(get_db),
):
    """Ofertas agrupadas por artículo, con la mejor oferta (precio unitario con promo) de cada centro."""
    stmt, interested = _filtered(db, q, None, category, when, True, hide_discarded, only_interested)
    offers = db.scalars(stmt).all()
    today = date.today()

    groups: dict[str, list[Offer]] = defaultdict(list)
    for o in offers:
        groups[offer_group(o) or o.product_key].append(o)

    result: list[OfferGroup] = []
    for key, items in groups.items():
        items.sort(key=sort_value)
        best_by_center: dict = {}
        for o in items:
            best_by_center.setdefault(o.center_id or o.store, o)
        chosen = sorted(best_by_center.values(), key=sort_value)
        best = chosen[0]
        best_val = sort_value(best)[1]
        outs = []
        for o in chosen:
            ci = CompareItem(**to_out(o, today).model_dump())
            val = sort_value(o)
            if best_val and val[0] == sort_value(best)[0] and o.unit_label == best.unit_label:
                ci.vs_best_pct = round((val[1] / best_val - 1) * 100, 1)
            outs.append(ci)
        name = next((o.generic_name for o in items if o.generic_name), None) or key
        image = next((x.image_path for x in outs if x.image_path), None)
        result.append(OfferGroup(
            key=key,
            name=name[:1].upper() + name[1:],
            category=best.category,
            image_path=image,
            unit_label=best.unit_label if sort_value(best)[0] == 0 else None,
            best_value=best_val,
            interest="interested" if any(matches(o.product_key, t) for o in items for t in interested) else None,
            offers=outs,
            total_offers=len(items),
        ))
    result.sort(key=lambda g: (g.interest is None, g.category or "zz", g.name))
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
    when: str = When,
    db: Session = Depends(get_db),
):
    """Compara un producto entre centros por precio unitario con promo (€/kg, €/l o €/ud)."""
    offers = db.scalars(_base_query(db, q, None, None, when, True)).all()
    by_unit: dict[str | None, list[Offer]] = defaultdict(list)
    for o in offers:
        by_unit[o.unit_label].append(o)
    today = date.today()
    groups: list[CompareGroup] = []
    for label, items in by_unit.items():
        items.sort(key=sort_value)
        best_val = sort_value(items[0])[1]
        out = []
        for o in items:
            item = CompareItem(**to_out(o, today).model_dump())
            if best_val:
                item.vs_best_pct = round((sort_value(o)[1] / best_val - 1) * 100, 1)
            out.append(item)
        groups.append(CompareGroup(unit_label=label, best=out[0], offers=out))
    groups.sort(key=lambda g: (g.unit_label is None, -len(g.offers)))
    return groups


@router.get("/{offer_id}", response_model=OfferOut)
def get_offer(offer_id: int, db: Session = Depends(get_db)):
    o = db.scalar(_load().where(Offer.id == offer_id))
    if not o:
        raise HTTPException(404, "Oferta no encontrada")
    return to_out(o)


@router.get("/{offer_id}/image")
def offer_image(offer_id: int, db: Session = Depends(get_db)):
    """Miniatura recortada del folleto."""
    o = db.scalar(select(Offer).options(undefer(Offer.thumb)).where(Offer.id == offer_id))
    if not o or not o.thumb:
        raise HTTPException(404, "Sin imagen")
    return Response(o.thumb, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=604800"})
