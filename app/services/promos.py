"""Interpreta promociones (2x1, 3x2, 2ª unidad al 50%, -30%, 2 por 3 €...).

`price` es el precio de UNA unidad (envase) sin aplicar la promoción multiunidad.
"""
import math
import re
import unicodedata
from dataclasses import dataclass


@dataclass
class Promo:
    kind: str              # none | nxm | nth_unit | bundle | percent | cashback
    buy: int               # unidades que hay que comprar para conseguir la promo
    pay_total: float       # lo que pagas por esas unidades
    effective_price: float  # precio por unidad con la promo aplicada
    label: str             # texto corto para la app

    def cost(self, quantity: float, price: float) -> float:
        """Coste de comprar `quantity` unidades aplicando la promo a los grupos completos."""
        if quantity <= 0:
            return 0.0
        if self.buy <= 1 or abs(quantity - round(quantity)) > 1e-6:
            return round(quantity * self.effective_price, 2)
        q = int(round(quantity))
        groups, rest = divmod(q, self.buy)
        return round(groups * self.pay_total + rest * price, 2)

    def tip(self, quantity: float) -> str | None:
        """Consejo si no estás comprando un múltiplo de la promo."""
        if self.buy <= 1 or quantity <= 0:
            return None
        q = int(math.ceil(quantity))
        if q % self.buy == 0:
            return None
        target = (q // self.buy + 1) * self.buy
        return f"Lleva {target} para aprovechar el {self.label.split(':')[0]}"


def _eur(v: float) -> str:
    return f"{v:.2f}".replace(".", ",") + " €"


def _clean(note: str) -> str:
    t = unicodedata.normalize("NFKD", note or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", t).strip()


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _nxm(n: int, m: int, price: float) -> Promo:
    pay = round(price * m, 2)
    return Promo("nxm", n, pay, round(pay / n, 4), f"{n}x{m}: compra {n}, pagas {_eur(pay)}")


def parse_promo(note: str | None, price: float, original_price: float | None = None) -> Promo:
    none = Promo("none", 1, round(price, 2), round(price, 4), "")
    if not note or not price or price <= 0:
        return none
    t = _clean(note)

    # Acumula en tarjeta / cheque / saldo: no rebaja el precio en caja
    if re.search(r"acumul|cheque|saldo|reembolso", t):
        return Promo("cashback", 1, round(price, 2), round(price, 4), note.strip())

    # "2 por 3 €", "3 x 5,00 €", "2 unidades por 4,50€"
    m = re.search(r"(\d+)\s*(?:x|por|×|unidades por|uds por|uds\.? por)\s*(\d+(?:[.,]\d{1,2})?)\s*(?:€|eur)", t)
    if m:
        n, total = int(m.group(1)), _num(m.group(2))
        if 2 <= n <= 12 and total > 0:
            return Promo("bundle", n, round(total, 2), round(total / n, 4),
                         f"{n} por {_eur(total)}: compra {n}, pagas {_eur(total)}")

    # "lleva 3 paga 2"
    m = re.search(r"lleva\s*(\d+)\s*,?\s*paga\s*(\d+)", t)
    if m:
        n, k = int(m.group(1)), int(m.group(2))
        if 1 <= k < n <= 12:
            return _nxm(n, k, price)

    # "2x1", "3x2", "4 x 3"
    m = re.search(r"(?<![\d.,])(\d{1,2})\s*[x×]\s*(\d{1,2})(?![\d.,]|\s*(?:€|eur|g|kg|ml|cl|l)\b)", t)
    if m:
        n, k = int(m.group(1)), int(m.group(2))
        if 1 <= k < n <= 12:
            return _nxm(n, k, price)

    # "2ª unidad gratis", "3a unidad de regalo"
    m = re.search(r"(\d+)\s*(?:a|o)?\s*(?:unidad|ud)\.?\s*(?:gratis|de regalo|regalo)", t)
    if m:
        n = int(m.group(1))
        if 2 <= n <= 12:
            return _nxm(n, n - 1, price)

    # "2ª unidad al 50%", "2a ud -70%", "2ª unidad con 70% de descuento", "segunda unidad al 50%"
    t2 = t.replace("segunda", "2a").replace("tercera", "3a")
    m = re.search(r"(\d+)\s*(?:a|o)?\s*(?:unidad|ud)\.?\s*(?:al|a|con|con un|-)?\s*-?\s*(\d{1,3})\s*%", t2)
    if m:
        n, d = int(m.group(1)), int(m.group(2))
        if 2 <= n <= 12 and 0 < d <= 100:
            pay = round(price * (n - 1) + price * (1 - d / 100), 2)
            return Promo("nth_unit", n, pay, round(pay / n, 4),
                         f"{n}ª unidad -{d}%: compra {n}, pagas {_eur(pay)}")

    # "-30%", "30% dto", "30 % de descuento"
    m = re.search(r"(\d{1,2})\s*%", t)
    if m:
        d = int(m.group(1))
        if 0 < d < 100:
            if original_price and price < original_price * 0.98:
                eff = price  # el precio mostrado ya lleva el descuento
            else:
                eff = round(price * (1 - d / 100), 2)
            return Promo("percent", 1, eff, round(eff, 4), f"-{d}%: pagas {_eur(eff)}")

    return none
