"""Emparejar nombres de productos y ordenar ofertas de la más barata a la más cara."""
from collections import Counter

_STOPWORDS = {
    "de", "del", "la", "el", "los", "las", "con", "sin", "en", "y", "para",
    "pack", "uds", "ud", "unidades", "unidad",
    "kg", "gr", "ml", "cl", "dl", "lt", "lts",
}


def significant_tokens(key: str) -> list[str]:
    """Palabras útiles para buscar: 'leche entera pascual 1 l' -> ['leche', 'entera', 'pascual']."""
    return [t for t in (key or "").split() if len(t) >= 2 and t not in _STOPWORDS and not t.isdigit()]


def matches(offer_key: str, tokens: list[str]) -> bool:
    """True si TODAS las palabras aparecen en el nombre normalizado de la oferta."""
    return bool(tokens) and all(t in offer_key for t in tokens)


def rank_offers(offers: list) -> list:
    """Más barata primero.

    Se compara por precio unitario (€/kg, €/l o €/ud) dentro del grupo de unidad más frecuente,
    porque no se pueden comparar kilos con litros. El resto va después, ordenado por precio.
    """
    with_unit = [o for o in offers if o.unit_label and o.unit_price is not None]
    if not with_unit:
        return sorted(offers, key=lambda o: o.price)
    label = Counter(o.unit_label for o in with_unit).most_common(1)[0][0]
    main = sorted((o for o in with_unit if o.unit_label == label), key=lambda o: o.unit_price)
    rest = sorted((o for o in offers if o not in main), key=lambda o: o.price)
    return main + rest
