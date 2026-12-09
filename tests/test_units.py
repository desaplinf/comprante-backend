from app.services.units import compute_unit_price
from app.services.text import normalize
from app.services.extractor import parse_json_array, to_float, to_date


def test_leche_pack():
    # Pack 6 x 1 L a 5,94 € -> 0,99 €/l
    info = compute_unit_price(5.94, 6, 1, "l")
    assert info.unit_label == "l" and info.unit_price == 0.99 and info.total_value == 6


def test_gramos_a_kilo():
    # 500 g a 1,25 € -> 2,50 €/kg
    info = compute_unit_price(1.25, None, 500, "g")
    assert info.unit_label == "kg" and info.unit_price == 2.5


def test_multipack_gramos():
    # 4 x 125 g a 1,60 € -> 3,20 €/kg
    info = compute_unit_price(1.60, 4, 125, "gr")
    assert info.unit_price == 3.2 and info.total_value == 500


def test_centilitros():
    # 33 cl a 0,66 € -> 2,00 €/l
    assert compute_unit_price(0.66, None, 33, "cl").unit_price == 2.0


def test_docena_huevos():
    # 1 docena a 3,00 € -> 0,25 €/ud
    info = compute_unit_price(3.0, None, 1, "docena")
    assert info.unit_label == "ud" and info.unit_price == 0.25


def test_por_kilo():
    assert compute_unit_price(3.99, None, 1, "kg").unit_price == 3.99


def test_datos_incompletos():
    assert compute_unit_price(2.0, None, None, "g") is None
    assert compute_unit_price(2.0, None, 500, "xyz") is None
    assert compute_unit_price(0, None, 500, "g") is None


def test_normalize():
    assert normalize("Leche ENTERA 1 L.") == "leche entera 1 l"
    assert normalize("Jamón Serrano") == "jamon serrano"


def test_parse_json():
    txt = '```json\n[{"product_name": "Leche", "price": 1.1}]\n```'
    assert parse_json_array(txt) == [{"product_name": "Leche", "price": 1.1}]
    assert parse_json_array("sin ofertas") == []
    assert parse_json_array("[ roto") == []


def test_conversiones():
    assert to_float("2,49 €") == 2.49
    assert to_float(None) is None
    assert str(to_date("2026-12-14")) == "2026-12-14"
    assert to_date("mañana") is None


def test_parse_objeto_con_lista():
    txt = '{"ofertas": [{"product_name": "Pan", "price": 0.5}]}'
    assert parse_json_array(txt) == [{"product_name": "Pan", "price": 0.5}]
    assert parse_json_array("{}") == []
