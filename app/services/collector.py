"""Orquesta la recogida: descarga -> interpretación con IA -> guardado de catálogos y ofertas."""
import hashlib
import logging
from datetime import date, datetime
from types import SimpleNamespace

from sqlalchemy import or_, select

from .. import config
from ..database import SessionLocal
from ..models import BasketItem, Catalog, Center, Offer, PendingUpload, ShoppingItem, Source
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

def find_known_catalog(db, data) -> Catalog | None:
    """Busca el folleto en el historial (de cualquier fuente) por su huella o por el hash de sus imágenes."""
    conds = [Catalog.content_hash == data.content_hash]
    if data.fingerprint:
        conds.append(Catalog.fingerprint == data.fingerprint)
    return db.scalar(select(Catalog).where(or_(*conds)).order_by(Catalog.id.desc()))


def _retire_others(db, source: Source, keep_id: int | None) -> None:
    """La fuente publica ahora otro folleto: los anteriores sin fechas en vigor se ocultan (quedan en el historial)."""
    today = date.today()
    for old in source.catalogs:
        if old.id == keep_id or old.status in ("replaced", "expired", "ignored"):
            continue
        if old.valid_to is None or old.valid_to < today:
            old.status = "replaced"


LAST_PAGE_ERROR = ""


def _release(db, source: Source) -> SimpleNamespace:
    """Copia los datos de la fuente y libera la conexión a la base de datos antes de un trabajo largo
    con la IA (Neon corta las conexiones que pasan minutos sin uso)."""
    snap = SimpleNamespace(id=source.id, center_id=source.center_id, store=source.store, name=source.name)
    db.commit()
    return snap


def _read_pages(source: Source, data, page_numbers: list[int]) -> tuple[list[Offer], list[int]]:
    """Pasa por la IA solo las páginas indicadas. Devuelve (ofertas, páginas que fallaron)."""
    global LAST_PAGE_ERROR
    LAST_PAGE_ERROR = ""
    provider = get_provider()
    offers: list[Offer] = []
    failed: list[int] = []
    for idx, page_no in enumerate(page_numbers):
        if page_no < 1 or page_no > len(data.images):
            continue
        img = data.images[page_no - 1]
        try:
            raws = provider.from_image(img.data, img.media_type, source.store)
        except Exception as exc:  # una página fallida no debe tirar todo el catálogo
            failed.append(page_no)
            LAST_PAGE_ERROR = LAST_PAGE_ERROR or str(exc)[:300]
            log.warning("  página %d falló: %s", page_no, exc)
            if "cupo" in str(exc).lower() or "401" in str(exc) or "403" in str(exc):
                # Sin cupo o clave no válida: no tiene sentido seguir; el resto se reintenta otro día
                failed += [p for p in page_numbers[idx + 1:] if 1 <= p <= len(data.images)]
                break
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
    return offers, failed


def _pages(text: str | None) -> list[int]:
    return [int(x) for x in (text or "").split(",") if x.strip().isdigit()]


def _collect_catalog(db, source: Source, force: bool) -> None:
    """Fuente con la URL de un folleto concreto."""
    _process_catalog(db, source, source.url, source.name, retire=True)


def _process_catalog(db, source: Source, url: str, title_hint: str, retire: bool, data=None) -> str:
    """Trata un folleto. Uno ya tratado NUNCA se vuelve a pasar por la IA (aunque se pida force).

    Devuelve 'known', 'new', 'expired' o 'empty'.
    """
    if data is None:
        db.commit()  # no tener la conexión abierta mientras se descarga el folleto
        data = fetcher.fetch_catalog(url)
    now = datetime.utcnow()
    today = date.today()

    known = find_known_catalog(db, data)
    if known is not None:
        known.last_seen = now
        known.times_seen = (known.times_seen or 1) + 1
        if not known.fingerprint and data.fingerprint:
            known.fingerprint = data.fingerprint
        if known.status == "replaced" and (known.valid_to is None or known.valid_to >= today) \
                and known.source_id == source.id:
            known.status = "active"  # el folleto ha vuelto a publicarse: se vuelven a mostrar sus ofertas
        if retire and known.source_id == source.id:
            _retire_others(db, source, known.id)
        retry = _pages(known.failed_pages)
        if retry and known.status == "active":
            log.info("'%s': reintentando solo las páginas %s", source.name, retry)
            known_id = known.id
            extra, still = _read_pages(_release(db, source), data, retry)
            known = db.get(Catalog, known_id)
            for o in _dedupe(extra):
                o.catalog_id = known.id
                o.valid_from = o.valid_from or known.valid_from
                o.valid_to = o.valid_to or known.valid_to
                db.add(o)
            known.offers_found = (known.offers_found or 0) + len(extra)
            known.failed_pages = ",".join(map(str, still)) or None
        source.content_hash = data.content_hash
        source.last_status, source.last_checked = "unchanged", now
        source.last_error = (f"Folleto ya tratado el {known.fetched_at:%d/%m/%Y} "
                             f"({known.offers_found or 0} ofertas). No se vuelve a analizar.")
        log.info("'%s': folleto ya tratado (catálogo %s), se omite", source.name, known.id)
        return "known"

    # Folletos que son páginas web con la lista de productos (p. ej. Aldi): primero el texto (1 llamada)
    snap = _release(db, source)
    text_offers: list[Offer] = []
    if len(data.page_text) > 500:
        try:
            raws = get_provider().from_text(data.page_text, snap.store, extractor.FLYER_PAGE_HINT)
            text_offers = [o for o in (build_offer(r, snap) for r in raws) if o]
            log.info("  texto de la página: %d ofertas", len(text_offers))
        except Exception as exc:
            log.warning("  lectura del texto de la página falló: %s", exc)

    if len(text_offers) >= config.MIN_TEXT_OFFERS:
        offers, failed = text_offers, []
    else:
        offers, failed = _read_pages(snap, data, list(range(1, len(data.images) + 1)))
        offers = text_offers + offers
    if data.images and len(failed) == len(data.images) and not text_offers:
        # No se guarda en el historial: se reintentará entero en la próxima recogida
        raise RuntimeError(f"Falló la interpretación de todas las páginas del folleto. Motivo: {LAST_PAGE_ERROR}")
    if failed:
        log.warning("'%s': fallaron las páginas %s; se reintentarán solo esas", source.name, failed)

    offers = _dedupe(offers)
    valid_from = _most_common([o.valid_from for o in offers])
    valid_to = _most_common([o.valid_to for o in offers])
    expired = bool(valid_to and valid_to < today)

    title = title_hint
    if valid_from or valid_to:
        title = f"{title_hint} ({_fmt(valid_from)} - {_fmt(valid_to)})"
    catalog = Catalog(
        source_id=source.id, center_id=source.center_id, title=title[:200], url=url[:500],
        valid_from=valid_from, valid_to=valid_to, pages=len(data.images),
        content_hash=data.content_hash, fingerprint=data.fingerprint or None,
        status="expired" if expired else "active", offers_found=len(offers), times_seen=1,
        failed_pages=",".join(map(str, failed)) or None,
        fetched_at=now, last_seen=now,
    )
    db.add(catalog)
    db.flush()
    if retire:
        _retire_others(db, source, catalog.id)
    source.content_hash = data.content_hash
    source.last_checked = now

    if expired:
        # Queda en el historial (no se volverá a analizar) pero sin ofertas
        source.last_status = "expired"
        source.last_error = f"El folleto publicado ya caducó (hasta {_fmt(valid_to)}). No se guardan ofertas."
        return "expired"
    if not offers:
        source.last_status = "error"
        source.last_error = "No se detectó ninguna oferta con precio en ese folleto (queda en el historial)."
        return "empty"

    for o in offers:
        o.catalog_id = catalog.id
        o.valid_from = o.valid_from or valid_from
        o.valid_to = o.valid_to or valid_to
    db.add_all(offers)
    source.last_status, source.last_error = "ok", None
    log.info("'%s': catálogo %s con %d ofertas", source.name, title, len(offers))
    return "new"


# ------------------------------- Índice de folletos ------------------------

def _collect_index(db, source: Source, force: bool) -> None:
    """Página de la cadena que lista sus folletos: se tratan solo los que no están en el historial."""
    links = fetcher.discover_catalogs(source.url, source.store)
    now = datetime.utcnow()
    today = date.today()
    if not links:
        info = fetcher.LAST_INDEX
        raise RuntimeError(
            f"No se encontraron enlaces a folletos. Página leída: «{info.title}», "
            f"{info.total_links} enlaces en total (si son muy pocos, la web bloquea el navegador automático)."
        )

    urls = [u for u, _ in links]
    by_url = {c.url: c for c in db.scalars(select(Catalog).where(Catalog.url.in_(urls))).all()}
    counts = {"known": 0, "new": 0, "expired": 0, "empty": 0, "error": 0}
    errors: list[str] = []
    for url, title in links:
        known = by_url.get(url)
        if known is not None and not known.failed_pages:
            # Ya está en el historial: ni se descarga
            known.last_seen = now
            known.times_seen = (known.times_seen or 1) + 1
            if known.status == "replaced" and (known.valid_to is None or known.valid_to >= today):
                known.status = "active"
            counts["known"] += 1
            continue
        try:
            counts[_process_catalog(db, source, url, title, retire=False)] += 1
            db.commit()
        except Exception as exc:
            db.rollback()
            counts["error"] += 1
            errors.append(f"{title}: {str(exc)[:150]}")
            log.warning("  folleto %s falló: %s", url, exc)

    # Los folletos que la cadena ya no publica y no tienen fechas en vigor se ocultan
    source = db.get(Source, source.id)
    for c in source.catalogs:
        if c.url not in urls and c.status not in ("replaced", "expired", "ignored") \
                and (c.valid_to is None or c.valid_to < today):
            c.status = "replaced"

    source.last_checked = now
    summary = (f"{len(links)} folletos encontrados: {counts['new']} nuevos, {counts['known']} ya tratados, "
               f"{counts['expired']} caducados, {counts['error'] + counts['empty']} con problemas.")
    if counts["error"] == len(links):
        source.last_status = "error"
        source.last_error = summary + " " + " | ".join(errors)[:700]
    else:
        source.last_status = "ok" if counts["new"] else "unchanged"
        source.last_error = summary + (" " + " | ".join(errors)[:500] if errors else "")
    log.info("'%s': %s", source.name, summary)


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
        elif source.kind == "index":
            _collect_index(db, source, force)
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
    """Borra las ofertas caducadas. Los folletos caducados se quedan en el historial (status=expired)."""
    today = date.today()
    for cat in db.scalars(select(Catalog).where(Catalog.valid_to < today, or_(
            Catalog.status.is_(None), Catalog.status.not_in(("expired", "ignored"))))).all():
        cat.status = "expired"
    db.flush()
    n = db.query(Offer).filter(Offer.valid_to < today).delete(synchronize_session=False)
    expired_ids = select(Catalog.id).where(Catalog.status == "expired")
    n += db.query(Offer).filter(Offer.catalog_id.in_(expired_ids)).delete(synchronize_session=False)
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
    # Primero folletos y webs; los buscadores al final
    rows = db.execute(stmt.add_columns(Source.kind)).all()
    return [r[0] for r in sorted(rows, key=lambda r: r[1] == "search")]


# ------------------------------- PDF subido --------------------------------

def upload_source(db, center: Center) -> Source:
    """Fuente (inactiva) donde se guardan los folletos subidos a mano para ese centro."""
    src = db.scalar(select(Source).where(Source.center_id == center.id, Source.kind == "upload"))
    if src is None:
        src = Source(name=f"PDF subidos {center.name}", store=center.chain, kind="upload",
                     url=f"upload://{center.id}", active=False, center_id=center.id, last_status="never")
        db.add(src)
        db.commit()
        db.refresh(src)
    return src


def known_pdf(db, pdf: bytes) -> Catalog | None:
    fp = "pdf:" + hashlib.sha256(pdf).hexdigest()
    return db.scalar(select(Catalog).where(Catalog.fingerprint == fp))


def process_pending_uploads(max_attempts: int = 3) -> int:
    """GitHub Actions: analiza los PDF subidos que están esperando. Devuelve cuántos se trataron."""
    from sqlalchemy.orm import undefer

    db = SessionLocal()
    try:
        pending = db.scalars(select(PendingUpload).options(undefer(PendingUpload.pdf))
                             .where(PendingUpload.attempts < max_attempts).order_by(PendingUpload.id)).all()
        jobs = [(p.id, p.source_id, p.pdf, p.filename, p.title) for p in pending]
    finally:
        db.close()
    for pid, source_id, pdf, filename, title in jobs:
        log.info("PDF subido: %s", filename)
        ok = process_uploaded_pdf(source_id, pdf, filename, title)
        db = SessionLocal()
        try:
            p = db.get(PendingUpload, pid)
            if p is not None:
                if ok:
                    db.delete(p)  # ya está en el historial: no hace falta guardar el PDF
                else:
                    p.attempts += 1
                    p.last_error = (db.get(Source, source_id).last_error or "")[:1000]
                db.commit()
        finally:
            db.close()
    return len(jobs)


def process_uploaded_pdf(source_id: int, pdf: bytes, filename: str, title: str) -> bool:
    """Analiza un PDF subido. Devuelve True si quedó tratado (nuevo o ya conocido)."""
    db = SessionLocal()
    try:
        source = db.get(Source, source_id)
        source.last_status, source.last_error = "running", f"Analizando {filename}…"
        db.commit()
        data = fetcher.catalog_from_pdf(pdf)
        result = _process_catalog(db, source, f"upload://{source.center_id}/{filename}"[:500], title,
                                  retire=False, data=data)
        cat = known_pdf(db, pdf)
        pending_pages = _pages(cat.failed_pages) if cat else []
        if result == "known":
            source.last_status = "unchanged"
        elif result == "new":
            source.last_error = f"{filename}: analizado correctamente."
        if pending_pages:
            source.last_error = (f"{filename}: {cat.offers_found or 0} ofertas; quedan las páginas "
                                 f"{','.join(map(str, pending_pages))} (se reintentan en la próxima recogida). "
                                 f"Motivo: {LAST_PAGE_ERROR}")[:1000]
        source.last_checked = datetime.utcnow()
        db.commit()
        return not pending_pages
    except Exception as exc:
        db.rollback()
        source = db.get(Source, source_id)
        if source:
            source.last_status, source.last_error = "error", f"{filename}: {str(exc)[:900]}"
            source.last_checked = datetime.utcnow()
            db.commit()
        log.exception("Error analizando PDF subido %s", filename)
        return False
    finally:
        db.close()


def process_repo_pdfs(folder: str = "uploads") -> int:
    """PDF dejados en uploads/<id_centro>/ del repositorio (los sube Claude). Ya tratados → se saltan."""
    from pathlib import Path

    base = Path(folder)
    if not base.is_dir():
        return 0
    n = 0
    for pdf_path in sorted(base.glob("*/*.pdf")):
        if not pdf_path.parent.name.isdigit():
            continue
        pdf = pdf_path.read_bytes()
        db = SessionLocal()
        try:
            center = db.get(Center, int(pdf_path.parent.name))
            if center is None:
                log.warning("uploads: no existe el centro %s (%s)", pdf_path.parent.name, pdf_path.name)
                continue
            known = known_pdf(db, pdf)
            if known and not known.failed_pages:
                log.info("uploads: %s ya tratado, se omite", pdf_path.name)
                continue
            src = upload_source(db, center)
            source_id, title = src.id, f"{center.chain} · {pdf_path.stem}"[:180]
        finally:
            db.close()
        log.info("uploads: analizando %s para el centro %s", pdf_path.name, pdf_path.parent.name)
        process_uploaded_pdf(source_id, pdf, pdf_path.name, title)
        n += 1
    return n


def reclassify_offers(batch: int = 120) -> int:
    """Vuelve a asignar la categoría (con la IA) a las ofertas vigentes con categoría genérica o antigua."""
    from .extractor import CATEGORIES

    db = SessionLocal()
    try:
        rows = db.execute(select(Offer.id, Offer.product_name, Offer.category).where(
            or_(Offer.valid_to.is_(None), Offer.valid_to >= date.today()))).all()
    finally:
        db.close()
    todo = [(i, n) for i, n, c in rows if (c or "").strip().lower() not in CATEGORIES or (c or "").lower() == "otros"]
    if not todo:
        return 0
    provider = get_provider()
    changed = 0
    for k in range(0, len(todo), batch):
        part = todo[k:k + batch]
        try:
            result = provider.classify(part)
        except NotImplementedError:
            log.warning("El proveedor de IA no permite reclasificar")
            return changed
        except Exception as exc:
            log.warning("Reclasificación falló: %s", exc)
            continue
        cats = {int(r["id"]): str(r.get("category", "")).strip().lower()
                for r in result if isinstance(r, dict) and str(r.get("id", "")).isdigit()}
        db = SessionLocal()
        try:
            for oid, cat in cats.items():
                if cat in CATEGORIES:
                    db.query(Offer).filter(Offer.id == oid).update({Offer.category: cat})
                    changed += 1
            db.commit()
        finally:
            db.close()
        log.info("Reclasificadas %d/%d ofertas", min(k + batch, len(todo)), len(todo))
    return changed
