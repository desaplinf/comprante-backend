from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import Purchase, ShoppingItem
from ..schemas import PurchaseOut, RecentItem
from ..services.offerdata import group_key_for

router = APIRouter(prefix="/purchases", tags=["Historial de compras"])


@router.get("", response_model=list[PurchaseOut])
def list_purchases(limit: int = Query(10, ge=1, le=100), db: Session = Depends(get_db)):
    stmt = select(Purchase).options(selectinload(Purchase.items)).order_by(Purchase.created_at.desc()).limit(limit)
    return db.scalars(stmt).all()


@router.get("/recent-items", response_model=list[RecentItem])
def recent_items(purchases: int = Query(3, ge=1, le=20), db: Session = Depends(get_db)):
    """Artículos de las últimas compras (sin repetir), para 'Añadir últimas compras' en Mi lista."""
    rows = db.scalars(
        select(Purchase).options(selectinload(Purchase.items)).order_by(Purchase.created_at.desc()).limit(purchases)
    ).all()
    pending = {i.group_key or group_key_for(None, i.product_key)
               for i in db.scalars(select(ShoppingItem).where(ShoppingItem.checked.is_(False))).all()}
    found: dict[str, RecentItem] = {}
    for p in rows:
        for it in p.items:
            key = it.group_key or group_key_for(None, it.product_key)
            if key in found:
                found[key].times += 1
                continue
            found[key] = RecentItem(name=it.name, quantity=it.quantity, last_bought=p.created_at,
                                    times=1, in_list=key in pending)
    return sorted(found.values(), key=lambda r: (r.in_list, -r.times, r.name.lower()))


@router.delete("/{purchase_id}", status_code=204)
def delete_purchase(purchase_id: int, db: Session = Depends(get_db)):
    p = db.get(Purchase, purchase_id)
    if not p:
        raise HTTPException(404, "Compra no encontrada")
    db.delete(p)
    db.commit()
