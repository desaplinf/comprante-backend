import sys
import types

# httpx no está instalado en todos los entornos de prueba: basta un módulo vacío
sys.modules.setdefault("httpx", types.SimpleNamespace(HTTPError=Exception))
sys.modules.setdefault("dotenv", types.SimpleNamespace(load_dotenv=lambda *a, **k: None))

from app.services.fetcher import filter_flyer_links  # noqa: E402

INDEX = "https://www.aldi.es/folleto.html"


def test_filtra_folletos_aldi():
    links = [
        {"href": "https://www.aldi.es/folleto/semanal-50-2026.html", "text": "Folleto ALDI 7 al 13 diciembre"},
        {"href": "https://www.aldi.es/folleto/semanal-51-2026.html", "text": "Folleto 14 al 20 diciembre"},
        {"href": "https://www.aldi.es/folleto/juguetes-navidad.html", "text": "Catálogo de juguetes"},
        {"href": "https://www.aldi.es/folleto.html", "text": "Folletos"},
        {"href": "https://www.aldi.es/recetas.html", "text": "Recetas"},
        {"href": "https://www.facebook.com/aldi/folleto", "text": "Folleto en Facebook"},
        {"href": "https://cdn.otro.com/folleto-semana.pdf", "text": "Descargar PDF"},
    ]
    urls = [u for u, _ in filter_flyer_links(links, INDEX, "Aldi")]
    assert urls == [
        "https://www.aldi.es/folleto/semanal-50-2026.html",
        "https://www.aldi.es/folleto/semanal-51-2026.html",
        "https://cdn.otro.com/folleto-semana.pdf",
    ]


def test_sin_duplicados_y_titulo():
    links = [
        {"href": "https://www.consum.es/content/docs/x/folleto/OFERTA.pdf", "text": ""},
        {"href": "https://www.consum.es/content/docs/x/folleto/OFERTA.pdf#p2", "text": "Ver folleto"},
    ]
    res = filter_flyer_links(links, "https://www.consum.es/folletos", "Consum")
    assert len(res) == 1 and res[0][1].startswith("Consum · ")
