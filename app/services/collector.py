"""Orquesta la recopilación: descarga -> interpretación con Claude -> guardado de ofertas."""
import logging
from datetime import datetime

from sqlalchemy import select

from ..database import SessionLocal
from ..models import Source, Offer
from . import extractor, fetcher
from .providers import get_provider
from .text import normalize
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
    return Offer(
        source_id=source.id,
        store=source.store,
        product_name=name[:200],
        product_key=normalize(name)[:250],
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
    )


def _dedupe(offers: list[Offer]) -> list[Offer]:
    seen, result = set(), []
    for o in offers:
        key = (o.product_key, o.price)
        if key not in seen:
            seen.add(key)
            result.append(o)
    return result


def run_collection(source_id: int, force: bool = False) -> None:
    """Procesa una fuente. Pensada para ejecutarse en segundo plano."""
    db = SessionLocal()
    try:
        source = db.get(Source, source_id)
        if not source or not source.active:
            return
        source.last_status, source.last_error = "running", None
        db.commit()
        log.info("Recopilando '%s' (%s)", source.name, source.url)

        provider = get_provider()
        raw_offers: list[dict] = []

        if source.kind == "catalog":
            data = fetcher.fetch_catalog(source.url)
            new_hash = data.content_hash
            if not force and new_hash == source.content_hash and source.offers:
                source.last_status, source.last_checked = "unchanged", datetime.utcnow()
                db.commit()
                return
            errors = 0
            for i, img in enumerate(data.images, start=1):
                try:
                    raw_offers += provider.from_image(img.data, img.media_type, source.store)
                    log.info("  página %d/%d: %d ofertas acumuladas", i, len(data.images), len(raw_offers))
                except Exception as exc:  # una página fallida no debe tirar todo el catálogo
                    errors += 1
                    log.warning("  página %d falló: %s", i, exc)
            if errors == len(data.images):
                raise RuntimeError("Falló la interpretación de todas las páginas del folleto.")
        else:
            text, new_hash = fetcher.fetch_web_text(source.url)
            if not force and new_hash == source.content_hash and source.offers:
                source.last_status, source.last_checked = "unchanged", datetime.utcnow()
                db.commit()
                return
            raw_offers = provider.from_text(text, source.store)

        offers = _dedupe([o for o in (build_offer(r, source) for r in raw_offers) if o])
        if not offers:
            raise RuntimeError("No se detectó ninguna oferta con precio en esa fuente.")

        # Solo sustituimos las ofertas antiguas cuando ya tenemos las nuevas
        db.query(Offer).filter(Offer.source_id == source.id).delete()
        db.add_all(offers)
        source.content_hash = new_hash
        source.last_status, source.last_checked = "ok", datetime.utcnow()
        db.commit()
        log.info("'%s': %d ofertas guardadas", source.name, len(offers))
    except Exception as exc:
        db.rollback()
        source = db.get(Source, source_id)
        if source:
            source.last_status, source.last_error = "error", str(exc)[:1000]
            db.commit()
        log.exception("Error recopilando fuente %s", source_id)
    finally:
        db.close()


def run_collection_many(source_ids: list[int], force: bool = False) -> None:
    for sid in source_ids:  # uno detrás de otro para no saturar la API ni el navegador
        run_collection(sid, force)


def active_source_ids(db) -> list[int]:
    return list(db.scalars(select(Source.id).where(Source.active.is_(True))).all())
