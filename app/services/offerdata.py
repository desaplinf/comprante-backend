"""Cálculos comunes sobre ofertas: agrupación, promociones, vigencia y salida para la app."""
from datetime import date

from sqlalchemy import and_, func, or_, select

from .. import config

from ..models import Catalog, Center, Offer
from .matching import significant_tokens
from .promos import parse_promo
from .text import normalize


def group_key_for(generic_name: str | None, product_key: str | None) -> str:
    """Clave para agrupar el mismo artículo de distintas tiendas: 'leche entera'."""
    if generic_name and normalize(generic_name):
        return normalize(generic_name)[:120]
    tokens = significant_tokens(product_key or "")
    return " ".join(tokens[:2])[:120]


def offer_group(o: Offer) -> str:
    return o.group_key or group_key_for(o.generic_name, o.product_key)


def apply_promo(o: Offer) -> None:
    p = parse_promo(o.offer_note, o.price, o.original_price)
    o.promo_kind = p.kind
    o.promo_buy = p.buy
    o.promo_pay_total = p.pay_total
    o.effective_price = round(p.effective_price, 2)
    if o.unit_price is not None and o.price:
        o.effective_unit_price = round(o.unit_price * p.effective_price / o.price, 2)
    else:
        o.effective_unit_price = None


def promo_of(o: Offer):
    return parse_promo(o.offer_note, o.price, o.original_price)


def sort_value(o: Offer) -> tuple:
    """Para ordenar de más barato a más caro (precio unitario con promo, si existe)."""
    eup = o.effective_unit_price if o.effective_unit_price is not None else o.unit_price
    if eup is not None:
        return (0, eup)
    return (1, o.effective_price if o.effective_price is not None else o.price)


# ------------------------------ Vigencia -----------------------------------

def when_filter(when: str, today: date | None = None):
    """now = vigentes hoy; future = empiezan más adelante; all = vigentes + futuras."""
    today = today or date.today()
    hidden = select(Catalog.id).where(Catalog.status.in_(("replaced", "expired", "ignored")))
    not_expired = and_(
        or_(Offer.valid_to.is_(None), Offer.valid_to >= today),
        or_(Offer.catalog_id.is_(None), Offer.catalog_id.not_in(hidden)),
        category_allowed(),
    )
    started = or_(Offer.valid_from.is_(None), Offer.valid_from <= today)
    if when == "future":
        return and_(not_expired, Offer.valid_from > today)
    if when == "all":
        return not_expired
    return and_(not_expired, started)


def category_allowed():
    """Excluye las categorías que no interesan (electrónica, juguetes...)."""
    if not config.EXCLUDED_CATEGORIES:
        return Offer.id.is_not(None)
    return or_(Offer.category.is_(None), func.lower(Offer.category).not_in(config.EXCLUDED_CATEGORIES))


def selected_center_ids(db) -> list[int]:
    return list(db.scalars(select(Center.id).where(or_(Center.selected.is_(True), Center.selected.is_(None)))).all())


# ------------------------------ Salida -------------------------------------

def to_out(o: Offer, today: date | None = None):
    from ..schemas import OfferOut  # import perezoso para evitar ciclos

    today = today or date.today()
    if o.effective_price is None:
        apply_promo(o)  # ofertas antiguas sin calcular
    p = promo_of(o)
    cat = o.catalog
    if cat is not None:
        origin, ref = "catalog", f"Catálogo «{cat.title}»" + (f" · hoja {o.page}" if o.page else "")
    elif o.source is not None and o.source.kind == "search":
        origin, ref = "search", "Buscador de la web del centro"
    else:
        origin, ref = "web", "Web del centro"

    if o.has_thumb:
        image_path = f"/offers/{o.id}/image"
    else:
        image_path = o.image_url

    center = o.center
    return OfferOut(
        id=o.id,
        source_id=o.source_id,
        store=o.store,
        center_id=o.center_id,
        center_name=center.name if center else o.store,
        product_name=o.product_name,
        generic_name=o.generic_name,
        group_key=offer_group(o),
        brand=o.brand,
        category=o.category,
        price=o.price,
        original_price=o.original_price,
        offer_note=o.offer_note,
        promo_kind=p.kind,
        promo_buy=p.buy,
        promo_pay_total=p.pay_total,
        promo_label=p.label or None,
        effective_price=round(p.effective_price, 2),
        effective_unit_price=o.effective_unit_price,
        quantity_value=o.quantity_value,
        quantity_unit=o.quantity_unit,
        unit_price=o.unit_price,
        unit_label=o.unit_label,
        valid_from=o.valid_from,
        valid_to=o.valid_to,
        is_future=bool(o.valid_from and o.valid_from > today),
        origin=origin,
        reference=ref,
        catalog_id=o.catalog_id,
        catalog_title=cat.title if cat else None,
        catalog_from=cat.valid_from if cat else None,
        catalog_to=cat.valid_to if cat else None,
        page=o.page,
        image_path=image_path,
    )
