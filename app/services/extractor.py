"""Prompt común, lectura de respuestas JSON y conversión de valores."""
import json
import re
from datetime import date

SYSTEM_PROMPT = """Eres un extractor de datos de folletos y webs de supermercados españoles.
Recibirás una página de un folleto (imagen) o el texto de una web de ofertas.
Devuelve TODAS las ofertas de productos con precio visible, como un array JSON.
Cada elemento tiene exactamente estas claves:
- "product_name": nombre del producto tal como aparece (string)
- "generic_name": nombre genérico corto en minúsculas, sin marca ni tamaño (ej. "leche entera", "aceite de oliva virgen extra", "pechuga de pollo")
- "brand": marca o null
- "category": UNA de estas: fruta y verdura, carne, pescado, charcutería, lácteos, panadería, bebidas, despensa, congelados, limpieza, higiene, bebé, mascotas, hogar, textil, electrónica, informática, videojuegos, juguetes, otros
- "price": precio de UNA unidad/envase, número con punto decimal (ej. 2.49). NO apliques 2x1, 3x2 ni "2ª unidad": pon el precio de una sola unidad
- "original_price": precio anterior tachado o null
- "pack_count": número de envases si es un pack (ej. 6 en "pack 6 x 1 L"), o null
- "size_value": tamaño de cada envase (ej. 1, 500, 0.75), o null
- "size_unit": unidad del tamaño: g, kg, ml, cl, l o ud (o null)
- "offer_note": la promoción tal cual ("2x1", "3x2", "2ª unidad al 50%", "-30%", "2 por 3 €", "acumula 30% en tarjeta") o null
- "valid_from" y "valid_to": fechas ISO YYYY-MM-DD de vigencia si aparecen (en la página o en la portada del folleto), o null
- "box": SOLO en imágenes: recuadro de la FOTO del producto como [ymin, xmin, ymax, xmax] en escala 0-1000, o null
- "image_url": SOLO en webs: URL de la foto del producto si aparece en la lista IMAGENES, o null

Reglas:
- Si el producto se vende por peso con precio por kilo (ej. "3,99 €/kg"), pon price=3.99, size_value=1, size_unit="kg".
- Si hay varios productos con un solo precio (ej. "cualquier yogur 1,50 €"), crea un elemento por producto visible.
- Si las fechas aparecen sin año, usa el año de la fecha de hoy (o el siguiente si ya han pasado más de 2 meses).
- No inventes datos: si algo no se ve con claridad, usa null. Si no hay precio, no incluyas el producto.
- Responde SOLO con el array JSON, sin texto adicional ni bloques de código."""


def user_text(store: str, extra: str = "") -> str:
    base = f"Tienda: {store}. Fecha de hoy: {date.today().isoformat()}."
    return f"{base} {extra}".strip()


CATEGORIES = ["fruta y verdura", "carne", "pescado", "charcutería", "lácteos", "panadería", "bebidas",
              "despensa", "congelados", "limpieza", "higiene", "bebé", "mascotas", "hogar", "textil",
              "electrónica", "informática", "videojuegos", "juguetes", "otros"]

CLASSIFY_PROMPT = (
    "Clasifica productos de supermercado español. Recibirás líneas 'id: nombre del producto'. "
    "Devuelve SOLO un array JSON con un objeto por línea: {\"id\": número, \"category\": categoría}. "
    "La categoría debe ser exactamente una de: " + ", ".join(CATEGORIES) + ". "
    "Televisores, auriculares, altavoces, móviles, electrodomésticos pequeños y cámaras son 'electrónica'; "
    "ordenadores, tablets, impresoras y accesorios son 'informática'; consolas y juegos de consola son "
    "'videojuegos'; muñecos, juegos de mesa y juguetes son 'juguetes'."
)

FLYER_PAGE_HINT = ("Es la página web de un folleto de ofertas. Extrae todos los productos con precio "
                   "y las fechas de validez del folleto.")


def search_hint(query: str) -> str:
    return (f"Es una página de resultados de búsqueda de '{query}'. Devuelve como máximo 5 productos "
            f"que sean realmente '{query}' (los más baratos), con generic_name='{query.lower()}'.")


def parse_json_array(text: str) -> list[dict]:
    """Extrae la lista de ofertas de la respuesta del modelo.

    Acepta un array directo, un objeto que contenga un array (ej. {"ofertas": [...]})
    o un array dentro de un bloque ```json.
    """
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()

    data = None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("["), text.rfind("]")
        if start != -1 and end > start:
            try:
                data = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return []

    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    if not isinstance(data, list):
        return []
    return [d for d in data if isinstance(d, dict)]


def to_float(value) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace("€", "").replace(",", ".").strip())
    except ValueError:
        return None


def to_date(value) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
