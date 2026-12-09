"""Carga ofertas de ejemplo para probar la API y la app sin usar ninguna IA.

Uso (desde backend/, con el entorno virtual activo):
    python -m app.seed_demo
"""
from datetime import date, timedelta

from .database import SessionLocal, ensure_schema
from .models import Center, Source, Offer, Habitual, ShoppingItem
from .services.offerdata import apply_promo, group_key_for
from .services.text import normalize
from .services.units import compute_unit_price

# tienda, producto, categoría, precio, nº envases, tamaño, unidad, nota
DEMO = [
    ("Carrefour", "Leche entera Puleva pack 6", "lácteos", 5.94, 6, 1, "l", None),
    ("Lidl", "Leche entera Milbona pack 6", "lácteos", 5.34, 6, 1, "l", None),
    ("Dia", "Leche entera Pascual 1 L", "lácteos", 1.05, None, 1, "l", "2ª unidad al 50%"),
    ("Alcampo", "Yogur natural Danone pack 4", "lácteos", 1.80, 4, 125, "g", "3x2"),
    ("Alcampo", "Leche entera Alcampo pack 6", "lácteos", 5.70, 6, 1, "l", None),
    ("Carrefour", "Aceite de oliva virgen extra 1 L", "despensa", 8.99, None, 1, "l", None),
    ("Lidl", "Aceite de oliva virgen extra 750 ml", "despensa", 6.49, None, 750, "ml", None),
    ("Dia", "Aceite de oliva virgen extra 5 L", "despensa", 39.50, None, 5, "l", None),
    ("Carrefour", "Arroz redondo 1 kg", "despensa", 1.35, None, 1, "kg", None),
    ("Dia", "Arroz redondo 500 g", "despensa", 0.79, None, 500, "g", None),
    ("Alcampo", "Pechuga de pollo", "carne", 5.49, None, 1, "kg", None),
    ("Lidl", "Pechuga de pollo", "carne", 4.99, None, 1, "kg", None),
    ("Carrefour", "Yogur natural pack 8", "lácteos", 1.99, 8, 125, "g", None),
    ("Dia", "Yogur natural pack 4", "lácteos", 0.89, 4, 125, "g", None),
    ("Lidl", "Huevos camperos docena", "otros", 3.19, None, 1, "docena", None),
    ("Carrefour", "Huevos frescos 12 uds", "otros", 2.79, 12, 1, "ud", None),
    ("Alcampo", "Cerveza lata 33 cl pack 24", "bebidas", 16.80, 24, 33, "cl", None),
    ("Dia", "Cerveza lata 33 cl pack 12", "bebidas", 8.99, 12, 33, "cl", None),
    ("Lidl", "Plátano de Canarias", "fruta y verdura", 1.89, None, 1, "kg", None),
    ("Carrefour", "Detergente líquido 40 lavados", "limpieza", 9.99, None, 2, "l", None),
    ("Dia", "Papel higiénico 12 rollos", "higiene", 3.49, 12, 1, "ud", None),
]


def main() -> None:
    ensure_schema()
    db = SessionLocal()
    try:
        for s in db.query(Source).filter(Source.url.like("demo://%")).all():
            db.delete(s)
        db.commit()

        sources: dict[str, Source] = {}
        for store, name, cat, price, pack, size, unit, note in DEMO:
            if store not in sources:
                center = db.query(Center).filter(Center.chain == store).first()
                if center is None:
                    center = Center(chain=store, name=store, selected=True)
                    db.add(center)
                    db.flush()
                src = Source(name=f"Demo {store}", store=store, kind="web", center_id=center.id,
                             url=f"demo://{store.lower()}", last_status="ok")
                db.add(src)
                db.flush()
                sources[store] = src
            info = compute_unit_price(price, pack, size, unit)
            offer = Offer(
                source_id=sources[store].id, center_id=sources[store].center_id, store=store,
                product_name=name, product_key=normalize(name), category=cat, price=price, offer_note=note,
                group_key=group_key_for(None, normalize(name)),
                quantity_value=info.total_value if info else None,
                quantity_unit=info.total_unit if info else None,
                unit_price=info.unit_price if info else None,
                unit_label=info.unit_label if info else None,
                valid_from=date.today(), valid_to=date.today() + timedelta(days=7),
            )
            apply_promo(offer)
            db.add(offer)
        db.commit()

        # Lista y compras habituales de ejemplo (solo si todavía no tienes datos propios)
        if db.query(ShoppingItem).count() == 0 and db.query(Habitual).count() == 0:
            for name, qty in [("Leche entera", 2), ("Aceite de oliva", 1), ("Pechuga de pollo", 1),
                              ("Yogur natural", 1), ("Papel higiénico", 1), ("Pan de molde", 1)]:
                db.add(ShoppingItem(name=name, product_key=normalize(name), quantity=qty))
            db.add(Habitual(name="Huevos", product_key="huevos", status="interested"))
            db.add(Habitual(name="Cerveza", product_key="cerveza", status="discarded"))
            db.commit()

        print(f"Cargadas {len(DEMO)} ofertas de ejemplo en {len(sources)} tiendas.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
