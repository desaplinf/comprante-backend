"""Prompt común, lectura de respuestas JSON y conversión de valores."""
import json
import re
from datetime import date

SYSTEM_PROMPT = """Eres un extractor de datos de folletos de supermercados españoles.
Recibirás una página de un folleto (imagen) o el texto de una web de ofertas.
Devuelve TODAS las ofertas de productos con precio visible, como un array JSON.
Cada elemento tiene exactamente estas claves:
- "product_name": nombre del producto tal como aparece (string)
- "brand": marca o null
- "category": categoría corta en español (fruta y verdura, carne, pescado, lácteos, panadería, bebidas, limpieza, higiene, congelados, despensa, otros)
- "price": precio final por la cantidad indicada, número con punto decimal (ej. 2.49)
- "original_price": precio anterior tachado o null
- "pack_count": número de envases si es un pack (ej. 6 en "pack 6 x 1 L"), o null
- "size_value": tamaño de cada envase (ej. 1, 500, 0.75), o null
- "size_unit": unidad del tamaño: g, kg, ml, cl, l o ud (o null)
- "offer_note": condición especial ("2ª unidad al 50%", "con tarjeta", "3x2") o null
- "valid_from" y "valid_to": fechas ISO YYYY-MM-DD de vigencia si aparecen en la página, o null

Reglas:
- Si el producto se vende por peso con precio por kilo (ej. "3,99 €/kg"), pon price=3.99, size_value=1, size_unit="kg".
- Si hay varios productos con un solo precio (ej. "cualquier yogur 1,50 €"), crea un elemento por producto visible.
- No inventes datos: si algo no se ve con claridad, usa null. Si no hay precio, no incluyas el producto.
- Responde SOLO con el array JSON, sin texto adicional ni bloques de código."""


def user_text(store: str) -> str:
    return f"Tienda: {store}. Fecha de hoy: {date.today().isoformat()}."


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
