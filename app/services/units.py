from dataclasses import dataclass

# unidad -> (etiqueta base, factor para convertir a la base)
_UNITS: dict[str, tuple[str, float]] = {
    "g": ("kg", 0.001), "gr": ("kg", 0.001), "grs": ("kg", 0.001),
    "gramo": ("kg", 0.001), "gramos": ("kg", 0.001),
    "kg": ("kg", 1.0), "kgs": ("kg", 1.0), "kilo": ("kg", 1.0), "kilos": ("kg", 1.0),
    "ml": ("l", 0.001), "cl": ("l", 0.01), "dl": ("l", 0.1),
    "l": ("l", 1.0), "lt": ("l", 1.0), "lts": ("l", 1.0),
    "litro": ("l", 1.0), "litros": ("l", 1.0),
    "ud": ("ud", 1.0), "uds": ("ud", 1.0), "u": ("ud", 1.0),
    "und": ("ud", 1.0), "unds": ("ud", 1.0),
    "unidad": ("ud", 1.0), "unidades": ("ud", 1.0),
    "docena": ("ud", 12.0),
}


@dataclass
class UnitInfo:
    total_value: float      # cantidad total en la unidad original (ej. 6 x 500 g -> 3000)
    total_unit: str         # unidad original normalizada (g, ml, ud...)
    unit_price: float       # precio por kg, l o ud
    unit_label: str         # "kg" | "l" | "ud"


def _clean_unit(unit: str | None) -> str | None:
    if not unit:
        return None
    return unit.strip().lower().rstrip(".")


def compute_unit_price(
    price: float,
    pack_count: float | None,
    size_value: float | None,
    size_unit: str | None,
) -> UnitInfo | None:
    """Calcula el precio por kg/l/ud. Devuelve None si faltan datos."""
    unit = _clean_unit(size_unit)
    if price is None or price <= 0 or not unit or unit not in _UNITS:
        return None
    if not size_value or size_value <= 0:
        return None
    count = pack_count if pack_count and pack_count > 0 else 1.0
    label, factor = _UNITS[unit]
    total = count * size_value
    base_quantity = total * factor
    if base_quantity <= 0:
        return None
    return UnitInfo(
        total_value=round(total, 3),
        total_unit=unit,
        unit_price=round(price / base_quantity, 2),
        unit_label=label,
    )
