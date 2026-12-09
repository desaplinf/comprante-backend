"""Informe del estado (se imprime al final de cada recogida en GitHub Actions).

Uso: python -m app.diag
"""
from datetime import date

from sqlalchemy import func, select

from .database import SessionLocal, ensure_schema
from .models import Catalog, Center, Offer, PendingUpload, Source
from .services.offerdata import when_filter


def report() -> str:
    lines: list[str] = []
    with SessionLocal() as db:
        lines.append(f"===== INFORME COMPRANTE ({date.today().isoformat()}) =====")
        lines.append("--- CENTROS: id | nombre | marcado | ofertas hoy | futuras")
        for c in db.scalars(select(Center).order_by(Center.id)).all():
            now = db.scalar(select(func.count(Offer.id)).where(Offer.center_id == c.id, when_filter("now"))) or 0
            fut = db.scalar(select(func.count(Offer.id)).where(Offer.center_id == c.id, when_filter("future"))) or 0
            lines.append(f"  {c.id} | {c.name} | {c.selected} | {now} | {fut}")
        lines.append("--- FUENTES: id | cadena | tipo | activa | estado | ofertas | error/resumen")
        for s in db.scalars(select(Source).order_by(Source.id)).all():
            n = db.scalar(select(func.count(Offer.id)).where(Offer.source_id == s.id)) or 0
            msg = (s.last_error or "").replace("\n", " ")[:300]
            lines.append(f"  {s.id} | {s.store} | {s.kind} | {s.active} | {s.last_status} | {n} | {msg}")
        lines.append("--- FOLLETOS: id | estado | ofertas | págs | fallidas | desde-hasta | título")
        for c in db.scalars(select(Catalog).order_by(Catalog.id)).all():
            lines.append(f"  {c.id} | {c.status} | {c.offers_found} | {c.pages} | {c.failed_pages or ''} | "
                         f"{c.valid_from}-{c.valid_to} | {c.title[:90]}")
        lines.append("--- CATEGORÍAS (ofertas no caducadas): categoría | nº")
        for cat, n in db.execute(select(Offer.category, func.count(Offer.id))
                                 .where((Offer.valid_to.is_(None)) | (Offer.valid_to >= date.today()))
                                 .group_by(Offer.category).order_by(func.count(Offer.id).desc())).all():
            lines.append(f"  {cat} | {n}")
        pend = db.scalars(select(PendingUpload).order_by(PendingUpload.id)).all()
        lines.append(f"--- PDF EN ESPERA: {len(pend)}")
        for p in pend:
            lines.append(f"  {p.id} | {p.filename} | intentos {p.attempts} | {(p.last_error or '')[:200]}")
        lines.append("--- MUESTRA DE OFERTAS VIGENTES (10)")
        for o in db.scalars(select(Offer).where(when_filter("now")).order_by(Offer.id.desc()).limit(10)).all():
            lines.append(f"  {o.store} | {o.product_name[:60]} | {o.price} | {o.offer_note or ''} | "
                         f"cat {o.catalog_id} hoja {o.page} | foto {bool(o.has_thumb)}")
    return "\n".join(lines)


if __name__ == "__main__":
    ensure_schema()
    print(report())
