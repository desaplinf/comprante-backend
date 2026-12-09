"""Descarga catálogos (PDF, imágenes o páginas web) y los convierte en imágenes/texto."""
import hashlib
import re
from dataclasses import dataclass, field

import httpx

from .. import config

IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


@dataclass
class PageImage:
    data: bytes
    media_type: str


@dataclass
class CatalogData:
    images: list[PageImage] = field(default_factory=list)
    content_hash: str = ""     # hash de las imágenes descargadas
    fingerprint: str = ""      # huella estable del folleto (para no tratarlo dos veces)
    page_text: str = ""        # texto de la página (folletos que son webs con la lista de productos)


def _hash_text(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def _hash_images(images: list[PageImage]) -> str:
    h = hashlib.sha256()
    for img in images:
        h.update(img.data)
    return h.hexdigest()


# ------------------------------- PDF ---------------------------------------

def pdf_to_images(data: bytes, max_pages: int | None = None) -> list[PageImage]:
    import fitz  # PyMuPDF (import perezoso)

    doc = fitz.open(stream=data, filetype="pdf")
    images: list[PageImage] = []
    for index, page in enumerate(doc):
        if index >= (max_pages or config.MAX_PAGES_PER_CATALOG):
            break
        rect = page.rect
        zoom = min(3.0, 1600 / max(rect.width, rect.height))
        images.append(_page_jpeg(page, zoom, fitz))
    doc.close()
    return images


def _page_jpeg(page, zoom: float, fitz) -> PageImage:
    """Página del PDF como JPEG (ocupa ~5 veces menos que PNG: menos memoria en el servidor)."""
    from io import BytesIO
    from PIL import Image

    for factor in (1.0, 0.7, 0.5):
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom * factor, zoom * factor), alpha=False)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        out = BytesIO()
        img.save(out, "JPEG", quality=85, optimize=True)
        data = out.getvalue()
        if len(data) < 4_500_000:  # límite de imagen de la API: 5 MB
            return PageImage(data, "image/jpeg")
    return PageImage(data, "image/jpeg")


# ------------------------------ Navegador ----------------------------------

def _prepare_page(page, url: str) -> None:
    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except Exception:
        pass
    # Aceptar cookies si aparece un botón típico (mejor esfuerzo)
    for label in ("Aceptar todas", "Aceptar todo", "Aceptar", "Accept all", "Accept"):
        try:
            page.get_by_role("button", name=label).first.click(timeout=1500)
            break
        except Exception:
            continue
    # Desplazarse para cargar imágenes diferidas
    page.evaluate(
        """async () => {
            for (let y = 0; y < document.body.scrollHeight; y += 700) {
                window.scrollTo(0, y);
                await new Promise(r => setTimeout(r, 150));
            }
            window.scrollTo(0, 0);
        }"""
    )


def _fetch_images_from_page(url: str) -> tuple[list[PageImage], list[str], str]:
    from playwright.sync_api import sync_playwright

    images: list[PageImage] = []
    used_urls: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=config.USER_AGENT, viewport={"width": 1280, "height": 1800}, locale="es-ES"
        )
        page = context.new_page()
        _prepare_page(page, url)
        try:
            text = page.inner_text("body").strip()[:55_000]
            imgs = page.evaluate(_IMAGES_JS)
            if imgs:
                text += "\n\nIMAGENES (texto alternativo -> url):\n" + "\n".join(imgs)[:15_000]
        except Exception:
            text = ""

        candidates = page.evaluate(
            """() => Array.from(document.images)
                .map(i => ({src: i.currentSrc || i.src, w: i.naturalWidth, h: i.naturalHeight}))
                .filter(i => i.src.startsWith('http') && i.w >= 600 && i.h >= 600)"""
        )
        seen: set[str] = set()
        with httpx.Client(follow_redirects=True, timeout=60, headers={"User-Agent": config.USER_AGENT}) as client:
            for cand in candidates:
                if cand["src"] in seen or len(images) >= config.MAX_PAGES_PER_CATALOG:
                    continue
                seen.add(cand["src"])
                try:
                    r = client.get(cand["src"])
                    media = r.headers.get("content-type", "").split(";")[0].strip().lower()
                    if r.status_code == 200 and media in IMAGE_TYPES and len(r.content) < 4_800_000:
                        images.append(PageImage(r.content, media))
                        used_urls.append(cand["src"].split("?")[0])
                except httpx.HTTPError:
                    continue

        if not images:  # Plan B: capturas de pantalla por tramos
            total = page.evaluate("document.documentElement.scrollHeight")
            y = 0
            while y < total and len(images) < config.MAX_PAGES_PER_CATALOG:
                shot = page.screenshot(
                    clip={"x": 0, "y": y, "width": 1280, "height": min(1400, total - y)},
                    full_page=True,
                )
                images.append(PageImage(shot, "image/png"))
                y += 1400
        browser.close()
    return images, used_urls, text


_IMAGES_JS = """() => Array.from(document.images)
    .filter(i => (i.currentSrc || i.src || '').startsWith('http') && i.naturalWidth >= 80 && (i.alt || '').trim().length > 3)
    .slice(0, 250)
    .map(i => (i.alt || '').trim().slice(0, 120) + ' -> ' + (i.currentSrc || i.src))"""


def _page_text(page, url: str) -> str:
    _prepare_page(page, url)
    text = page.inner_text("body").strip()[:55_000]
    try:
        imgs = page.evaluate(_IMAGES_JS)
    except Exception:
        imgs = []
    if imgs:
        text += "\n\nIMAGENES (texto alternativo -> url):\n" + "\n".join(imgs)[:15_000]
    return text


def fetch_web_text(url: str) -> tuple[str, str]:
    """Texto visible de una web de ofertas (con las fotos de los productos) y su hash."""
    from playwright.sync_api import sync_playwright

    check_robots(url)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=config.USER_AGENT, locale="es-ES")
        page = context.new_page()
        text = _page_text(page, url)
        browser.close()
    return text, hashlib.sha256(text.encode()).hexdigest()


def fetch_search_pages(url_template: str, queries: list[str]) -> dict[str, str]:
    """Abre el buscador de la web del centro para cada artículo. Devuelve {consulta: texto}."""
    from urllib.parse import quote_plus
    from playwright.sync_api import sync_playwright

    check_robots(url_template.replace("{q}", "leche"))
    result: dict[str, str] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=config.USER_AGENT, locale="es-ES")
        page = context.new_page()
        for q in queries:
            try:
                result[q] = _page_text(page, url_template.replace("{q}", quote_plus(q)))
            except Exception:
                continue
        browser.close()
    return result


# ------------------------------ Punto de entrada ---------------------------

def catalog_from_pdf(data: bytes) -> CatalogData:
    """Folleto PDF subido desde el ordenador."""
    if data[:4] != b"%PDF":
        raise RuntimeError("El fichero no es un PDF.")
    images = pdf_to_images(data, config.MAX_PAGES_UPLOAD)
    if not images:
        raise RuntimeError("El PDF no tiene páginas.")
    return CatalogData(images, _hash_images(images), "pdf:" + hashlib.sha256(data).hexdigest())


def fetch_catalog(url: str) -> CatalogData:
    """PDF directo, imagen directa o página con el folleto (navegador)."""
    check_robots(url)
    try:
        with httpx.Client(follow_redirects=True, timeout=60, headers={"User-Agent": config.USER_AGENT}) as client:
            r = client.get(url)
            r.raise_for_status()
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        if "pdf" in ctype or r.content[:4] == b"%PDF":
            images = pdf_to_images(r.content)
            return CatalogData(images, _hash_images(images), "pdf:" + hashlib.sha256(r.content).hexdigest())
        if ctype in IMAGE_TYPES:
            images = [PageImage(r.content, ctype)]
            h = _hash_images(images)
            return CatalogData(images, h, "img:" + h)
    except httpx.HTTPError:
        pass  # algunas webs bloquean descargas directas: probamos con el navegador

    images, used_urls, text = _fetch_images_from_page(url)
    if not images and len(text) < 300:
        raise RuntimeError("No se encontraron páginas del folleto en esa URL.")
    h = _hash_images(images) if images else hashlib.sha256(text.encode()).hexdigest()
    # Las URLs de las páginas son más estables que los bytes (los servidores recomprimen las imágenes)
    fingerprint = ("urls:" + _hash_text(*used_urls)) if used_urls else ("img:" + h)
    return CatalogData(images, h, fingerprint, text)


# ------------------------------ robots.txt ---------------------------------

_ROBOTS: dict[str, object] = {}


def allowed_by_robots(url: str) -> bool:
    """Respeta robots.txt: si la web prohíbe la lectura automática de esa ruta, no se lee."""
    from urllib.parse import urlsplit
    from urllib.robotparser import RobotFileParser

    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return True
    base = f"{parts.scheme}://{parts.netloc}"
    rp = _ROBOTS.get(base)
    if rp is None:
        rp = RobotFileParser()
        try:
            r = httpx.get(base + "/robots.txt", timeout=15, follow_redirects=True,
                          headers={"User-Agent": config.USER_AGENT})
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except httpx.HTTPError:
            rp.parse([])
        _ROBOTS[base] = rp
    return rp.can_fetch("*", url)


def check_robots(url: str) -> None:
    if not allowed_by_robots(url):
        raise RuntimeError("Esta web no permite la lectura automática de esa página (robots.txt).")


# ------------------------------ Índice de folletos -------------------------

_LINKS_JS = """() => Array.from(document.querySelectorAll('a[href]'))
  .filter(a => !a.closest('nav, header, footer, [role=navigation], [role=banner], [role=contentinfo], [class*=menu], [class*=Menu], [class*=breadcrumb]'))
  .map(a => ({
    href: a.href,
    img: a.querySelector('img') !== null,
    text: ((a.innerText || '') + ' ' + (a.title || '') + ' ' + (a.getAttribute('aria-label') || '')
           + ' ' + Array.from(a.querySelectorAll('img')).map(i => i.alt || '').join(' ')).trim().slice(0, 200)
}))"""

_FLYER_RE = re.compile(r"folleto|catalog|leaflet|flyer|revista|\.pdf(\?|$)", re.I)


class IndexInfo:
    """Diagnóstico de la página índice (para saber si la web nos bloquea)."""
    title: str = ""
    total_links: int = 0


LAST_INDEX = IndexInfo()


def discover_catalogs(index_url: str, chain: str) -> list[tuple[str, str]]:
    """Abre la página de folletos de la cadena y devuelve [(url, título)] de cada folleto enlazado."""
    from playwright.sync_api import sync_playwright

    check_robots(index_url)
    pdfs_red: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=config.USER_AGENT, locale="es-ES")
        page = context.new_page()

        def _on_response(resp):  # PDFs que la página descarga por su cuenta
            try:
                ctype = (resp.headers or {}).get("content-type", "")
                if "pdf" in ctype or resp.url.lower().split("?")[0].endswith(".pdf"):
                    pdfs_red.append(resp.url)
            except Exception:
                pass

        page.on("response", _on_response)
        _prepare_page(page, index_url)
        links = page.evaluate(_LINKS_JS)
        html = page.content()
        LAST_INDEX.title = (page.title() or "")[:120]
        LAST_INDEX.total_links = len(links)
        browser.close()

    return filter_flyer_links(links + pdf_links_from_html(html, pdfs_red, index_url), index_url, chain)


_PDF_IN_HTML = re.compile(r"""(?:(?:https?:)?//[^\s"'<>()]+?|/[^\s"'<>()/][^\s"'<>()]*?)\.pdf(?:\?[^\s"'<>()]*)?""", re.I)


def pdf_links_from_html(html: str, extra: list[str] | None = None, base: str = "") -> list[dict]:
    """PDFs que aparecen en el HTML (botones 'Descargar', visores, iframes) aunque no sean enlaces <a>."""
    from urllib.parse import urljoin

    out: list[dict] = []
    seen: set[str] = set()
    for m in _PDF_IN_HTML.finditer(html or ""):
        url = m.group(0).replace("\\/", "/")
        if url.startswith("//"):
            url = "https:" + url
        elif url.startswith("/"):
            url = urljoin(base, url) if base else ""
        if url.startswith("http") and url not in seen:
            seen.add(url)
            out.append({"href": url, "text": "", "img": False})
    for url in extra or []:
        if url not in seen:
            seen.add(url)
            out.append({"href": url, "text": "", "img": False})
    return out


def filter_flyer_links(links: list[dict], index_url: str, chain: str) -> list[tuple[str, str]]:
    """Se queda con los enlaces que parecen folletos de la propia cadena."""
    from urllib.parse import urlsplit

    host = urlsplit(index_url).netloc.split(":")[0]
    root = ".".join(host.split(".")[-2:])
    skip = [w.strip().lower() for w in config.CATALOG_SKIP_WORDS.split(",") if w.strip()]
    found: dict[str, str] = {}
    base_index = index_url.split("#")[0].rstrip("/")
    for link in links:
        href = (link.get("href") or "").split("#")[0]
        text = re.sub(r"\s+", " ", link.get("text") or "").strip()
        if not href.startswith("http") or href.rstrip("/") == base_index:
            continue
        link_host = urlsplit(href).netloc.split(":")[0]
        same_site = link_host.endswith(root)
        # El enlace debe parecer un folleto por su URL, o ser una tarjeta con imagen y texto de folleto
        if not _FLYER_RE.search(href) and not (same_site and link.get("img") and _FLYER_RE.search(text)):
            continue
        if not same_site and not href.lower().split("?")[0].endswith(".pdf"):
            continue  # solo folletos de la propia cadena (o PDF enlazados por ella)
        low = (href + " " + text).lower()
        if any(w in low for w in skip):
            continue
        title = text or href.rstrip("/").split("/")[-1]
        found.setdefault(href, f"{chain} · {title}"[:180])
        if len(found) >= config.MAX_CATALOGS_PER_INDEX:
            break
    return list(found.items())
