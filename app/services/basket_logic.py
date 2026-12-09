"""Buscar ofertas para un artículo y calcular el coste de la cesta en cada centro."""
from .matching import matches, significant_tokens
from .offerdata import offer_group, promo_of, sort_value


def candidates(group_key: str | None, product_key: str, offers: list) -> list:
    tokens = significant_tokens(product_key)
    found = [
        o for o in offers
        if (group_key and offer_group(o) == group_key) or matches(o.product_key, tokens)
    ]
    return sorted(found, key=sort_value)


def line_cost(offer, quantity: float) -> tuple[float, float, str | None]:
    """(unidades a coger, coste, consejo) aplicando la promoción de la oferta."""
    promo = promo_of(offer)
    cost = promo.cost(quantity, offer.price)
    return quantity, cost, promo.tip(quantity)
