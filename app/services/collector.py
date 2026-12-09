"""Orquesta la recogida: descarga -> interpretación con IA -> guardado de catálogos y ofertas."""
import hashlib
import logging
from datetime import date, datetime

from sqlalchemy import or_, select

from .. import config
from ..database import SessionLocal
from ..models import BasketItem, Catalog, Center, Offer, ShoppingItem, Source
from . import extractor, fetcher
from .offerdata import apply_promo, group_key_for
from .providers import get_provider
from .text import normalize
from .thumbs import crop_thumb
from .units import compute_unit_price

log = logging.getLogger("comprante.collector")


def build_offer(raw: dict, source: Source) -> Offer | None:
    name = str(raw.get("product_name") or "").strip()
    price = extractor.to_float(raw.get("price"))
    if not name or not price or price <= 0:
        return None

    info = compute_unit_price(
        price,
        extractor.to_float(raw.get("pack_count")),
        extractor.to_float(raw.get("size_value")),
        raw.get("size_unit"),
    )
    generic = str(raw["generic_name"]).strip()[:120] if raw.get("generic_name") else None
    image_url = str(raw.get("image_url") or "").strip()
    offer = Offer(
        source_id=source.id,
        center_id=source.center_id,
        store=source.store,
        product_name=name[:200],
        product_key=normalize(name)[:250],
        generic_name=generic,
        group_key=group_key_for(generic, normalize(name)),
        brand=(str(raw["brand"])[:100] if raw.get("brand") else None),
        category=(str(raw["category"])[:60] if raw.get("category") else None),
        price=price,
        original_price=extractor.to_float(raw.get("original_price")),
        offer_note=(str(raw["offer_note"])[:200] if raw.get("offer_note") else None),
        quantity_value=info.total_value if info else None,
        quantity_unit=info.total_unit if info else None,
        unit_price=info.unit_price if info else None,
        unit_label=info.unit_label if info else None,
        valid_from=extractor.to_date(raw.get("valid_from")),
        valid_to=extractor.to_date(raw.get("valid_to")),
        image_url=image_url[:500] if image_url.startswith("http") else None,
        has_thumb=False,
    )
    apply_promo(offer)
    return offer


def _dedupe(offers: list[Offer]) -> list[Offer]:
    seen, result = set(), []
    for o in offers:
        key = (o.product_key, o.price, o.offer_note)
        if key not in seen:
            seen.add(key)
            result.append(o)
    return result


def _most_common(values: list) -> object | None:
    values = [v for v in values if v]
    return max(set(values), key=values.count) if values else None


def _fmt(d: date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else "?"


# ------------------------------- Catálogos ---------------------------------

def _collect_catalog(db, source: Source, force: bool) -> None:
    data = fetcher.fetch_catalog(source.url)
    now = datetime.utcnow()
    same = db.scalar(select(Catalog).where(Catalog.source_id == source.id, Catalog.content_hash == data.content_hash))
    if same and not force:
        same.last_seen = now
        source.content_hash = data.content_hash
        source.last_status, source.last_checked = "unchanged", now
        return

    provider = get_provider()
    offers: list[Offer] = []
    errors = 0
    for page_no, img in enumerate(data.images, start=1):
        try:
            raws = provider.from_image(img.data, img.media_type, source.store)
        except Exception as exc:  # una página fallida no debe tirar todo el catálogo
            errors += 1
            log.warning("  página %d falló: %s", page_no, exc)
            continue
        for raw in raws:
            offer = build_offer(raw, source)
            if not offer:
                continue
            offer.page = page_no
            thumb = crop_thumb(img.data, raw.get("box"))
            if thumb:
                offer.thumb, offer.has_thumb = thumb, True
            offers.append(offer)
        log.info("  página %d/%d: %d ofertas acumuladas", page_no, len(data.images), len(offers))
    if data.images and errors == len(data.images):
        raise RuntimeError("Falló la interpretación de todas las páginas del folleto.")

    offers = _dedupe(offers)
    if not offers:
        raise RuntimeError("No se detectó ninguna oferta con precio en ese folleto.")

    # Fechas del catálogo: las más repetidas en sus páginas
    valid_from = _most_common([o.valid_from for o in offers])
    valid_to = _most_common([o.valid_to for o in offers])
    today = date.today()
    if valid_to and valid_to < today:
        source.content_hash = data.content_hash
        source.last_status, source.last_checked = "expired", now
        source.last_error = f"El folleto publicado ya caducó (hasta {_fmt(valid_to)}). No se guarda."
        return

    # Los catálogos anteriores de esta fuente se quitan salvo que sigan en vigor según sus fechas
    for old in list(source.catalogs):
        if same is not None and old.id == same.id:
            continue
        if old.valid_to is None or old.valid_to < today:
            db.delete(old)
    if same is not None:
        db.delete(same)  # se vuelve a crear (force)
    db.flush()

    title = source.name
    if valid_from or valid_to:
        title = f"{source.name} ({_fmt(valid_from)} - {_fmt(valid_to)})"
    catalog = Catalog(
        source_id=source.id, center_id=source.center_id, title=title[:200], url=source.url,
        valid_from=valid_from, valid_to=valid_to, pages=len(data.images),
        content_hash=data.content_hash, fetched_at=now, last_seen=now,
    )
    db.add(catalog)
    db.flush()
    for o in offers:
        o.catalog_id = catalog.id
        o.valid_from = o.valid_from or valid_from
        o.valid_to = o.valid_to or valid_to
    db.add_all(offers)
    source.content_hash = data.content_hash
    source.last_status, source.last_checked = "ok", now
    log.info("'%s': catálogo %s con %d ofertas", source.name, title, len(offers))


# ------------------------------- Webs --------------------------------------

def _replace_offers(db, source: Source, offers: list[Offer], new_hash: str) -> None:
    db.query(Offer).filter(Offer.source_id == source.id, Offer.catalog_id.is_(None)).delete()
    db.add_all(offers)
    source.content_hash = new_hash
    source.last_status, source.last_checked = "ok", datetime.utcnow()


def _collect_web(db, source: Source, force: bool) -> None:
    text, new_hash = fetcher.fetch_web_text(source.url)
    if not force and new_hash == source.content_hash and source.offers:
        source.last_status, source.last_checked = "unchanged", datetime.utcnow()
        return
    raws = get_provider().from_text(text, source.store)
    offers = _dedupe([o for o in (build_offer(r, source) for r in raws) if o])
    if not offers:
        raise RuntimeError("No se detectó ninguna oferta con precio en esa web.")
    _replace_offers(db, source, offers, new_hash)
    log.info("'%s': %d ofertas de la web", source.name, len(offers))


def search_queries(db) -> list[str]:
    """Artículos pendientes de Mi lista y de la Cesta (sin repetir)."""
    names = list(db.scalars(select(ShoppingItem.name).where(ShoppingItem.checked.is_(False))).all())
    names += list(db.scalars(select(BasketItem.name)).all())
    seen, result = set(), []
    for n in names:
        key = normalize(n)
        if key and key not in seen:
            seen.add(key)
            result.append(n.strip())
    return result[: config.MAX_SEARCH_ITEMS]


def _collect_search(db, source: Source, force: bool) -> None:
    if "{q}" not in source.url:
        raise RuntimeError("La URL del buscador debe contener {q} donde va el artículo.")
    queries = search_queries(db)
    if not queries:
        source.last_status, source.last_checked = "unchanged", datetime.utcnow()
        source.last_error = "No hay artículos en Mi lista ni en la Cesta para buscar."
        return
    pages = fetcher.fetch_search_pages(source.url, queries)
    provider = get_provider()
    offers: list[Offer] = []
    for q, text in pages.items():
        try:
            raws = provider.from_text(text, source.store, extractor.search_hint(q))
        except Exception as exc:
            log.warning("  búsqueda '%s' falló: %s", q, exc)
            continue
        for raw in raws[:5]:
            raw["generic_name"] = raw.get("generic_name") or q
            offer = build_offer(raw, source)
            if offer:
                offers.append(offer)
    new_hash = hashlib.sha256("|".join(sorted(pages)).encode()).hexdigest()
    _replace_offers(db, source, _dedupe(offers), new_hash)
    log.info("'%s': %d resultados para %d artículos", source.name, len(offers), len(pages))


# ------------------------------- Ejecución ---------------------------------

def run_collection(source_id: int, force: bool = False) -> None:
    """Procesa una fuente. Pensada para ejecutarse en segundo plano o desde GitHub Actions."""
    db = SessionLocal()
    try:
        source = db.get(Source, source_id)
        if not source or not source.active:
            return
        source.last_status, source.last_error = "running", None
        db.commit()
        log.info("Recogiendo '%s' (%s)", source.name, source.url)

        if source.kind == "catalog":
            _collect_catalog(db, source, force)
        elif source.kind == "search":
            _collect_search(db, source, force)
        else:
            _collect_web(db, source, force)
        db.commit()
    except Exception as exc:
        db.rollback()
        source = db.get(Source, source_id)
        if source:
            source.last_status, source.last_error = "error", str(exc)[:1000]
            source.last_checked = datetime.utcnow()
            db.commit()
        log.exception("Error recogiendo fuente %s", source_id)
    finally:
        db.close()


def run_collection_many(source_ids: list[int], force: bool = False) -> None:
    for sid in source_ids:  # uno detrás de otro para no saturar la IA ni el navegador
        run_collection(sid, force)


def purge_expired(db) -> int:
    """Quita catálogos y ofertas cuya fecha de fin ya pasó."""
    today = date.today()
    n = 0
    for cat in db.scalars(select(Catalog).where(Catalog.valid_to < today)).all():
        db.delete(cat)
        n += 1
    db.flush()
    n += db.query(Offer).filter(Offer.valid_to < today).delete(synchronize_session=False)
    db.commit()
    return n


def active_source_ids(db, only_selected_centers: bool = True, kinds: list[str] | None = None) -> list[int]:
    stmt = select(Source.id).where(Source.active.is_(True))
    if only_selected_centers:
        stmt = stmt.outerjoin(Center, Source.center_id == Center.id).where(
            or_(Source.center_id.is_(None), Center.selected.is_(True), Center.selected.is_(None))
        )
    if kinds:
        stmt = stmt.where(Source.kind.in_(kinds))
    # Primero catálogos y webs; los buscadores al final
    rows = db.execute(stmt.add_columns(Source.kind)).all()
    return [r[0] for r in sorted(rows, key=lambda r: r[1] == "search")]
