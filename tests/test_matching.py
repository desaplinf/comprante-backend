from types import SimpleNamespace as O
from app.services.matching import significant_tokens, matches, rank_offers
from app.services.text import normalize


def test_tokens():
    assert significant_tokens(normalize("Leche entera Pascual 1 L")) == ["leche", "entera", "pascual"]
    assert significant_tokens(normalize("pack de 6")) == []


def test_matches():
    key = normalize("Leche entera Puleva pack 6")
    assert matches(key, significant_tokens("leche entera"))
    assert not matches(key, significant_tokens("leche desnatada"))
    assert not matches(key, [])


def test_rank_por_precio_unitario():
    a = O(unit_label="l", unit_price=0.99, price=5.94, store="A")
    b = O(unit_label="l", unit_price=0.89, price=5.34, store="B")
    c = O(unit_label="kg", unit_price=3.0, price=2.0, store="C")
    d = O(unit_label=None, unit_price=None, price=1.0, store="D")
    assert [o.store for o in rank_offers([a, c, d, b])] == ["B", "A", "D", "C"]


def test_rank_sin_unidades():
    x = O(unit_label=None, unit_price=None, price=3.0, store="X")
    y = O(unit_label=None, unit_price=None, price=2.0, store="Y")
    assert [o.store for o in rank_offers([x, y])] == ["Y", "X"]
