from app.services.promos import parse_promo


def test_sin_promo():
    p = parse_promo(None, 2.0)
    assert p.kind == "none" and p.buy == 1 and p.effective_price == 2.0


def test_2x1():
    p = parse_promo("2x1", 3.0)
    assert (p.kind, p.buy, p.pay_total, p.effective_price) == ("nxm", 2, 3.0, 1.5)


def test_3x2_y_4x3():
    p = parse_promo("3x2", 1.5)
    assert p.buy == 3 and p.pay_total == 3.0 and p.effective_price == 1.0
    p = parse_promo("Promoción 4 x 3", 2.0)
    assert p.buy == 4 and p.pay_total == 6.0


def test_segunda_unidad():
    p = parse_promo("2ª unidad al 50%", 2.0)
    assert (p.kind, p.buy, p.pay_total, p.effective_price) == ("nth_unit", 2, 3.0, 1.5)
    p = parse_promo("2ª ud. -70%", 10.0)
    assert p.pay_total == 13.0 and p.effective_price == 6.5
    p = parse_promo("Segunda unidad al 70%", 10.0)
    assert p.pay_total == 13.0
    p = parse_promo("3ª unidad gratis", 1.0)
    assert p.buy == 3 and p.pay_total == 2.0


def test_lote_por_precio():
    p = parse_promo("2 por 3 €", 1.99)
    assert (p.kind, p.buy, p.pay_total, p.effective_price) == ("bundle", 2, 3.0, 1.5)
    p = parse_promo("3 x 5,00 €", 2.0)
    assert p.kind == "bundle" and p.buy == 3 and p.pay_total == 5.0


def test_porcentaje():
    assert parse_promo("-30%", 10.0).effective_price == 7.0
    # el precio ya viene rebajado respecto al tachado
    assert parse_promo("-30%", 7.0, original_price=10.0).effective_price == 7.0


def test_no_confundir_tamanos():
    assert parse_promo("pack 6 x 1 l", 5.94).kind == "none"
    assert parse_promo("4x125 g", 1.6).kind == "none"


def test_cashback():
    p = parse_promo("Acumula 30% en tu tarjeta", 4.0)
    assert p.kind == "cashback" and p.effective_price == 4.0


def test_coste_y_consejo():
    p = parse_promo("3x2", 1.0)
    assert p.cost(3, 1.0) == 2.0
    assert p.cost(4, 1.0) == 3.0
    assert p.tip(2) == "Lleva 3 para aprovechar el 3x2"
    assert p.tip(3) is None
