from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Source
from ..services.collector import active_source_ids
from ..services.remote import dispatch_collection

router = APIRouter(prefix="/remote-collect", tags=["Recogida bajo demanda"])


@router.post("")
def remote_collect(
    kind: str = Query("all", pattern="^(all|offers|search)$",
                      description="all = todo · offers = folletos y webs · search = buscar Mi lista/Cesta en las webs"),
    force: bool = False,
    db: Session = Depends(get_db),
):
    """Lanza la recogida en GitHub Actions para los centros marcados."""
    kinds = {"all": None, "offers": ["catalog", "index", "web"], "search": ["search"]}[kind]
    ids = active_source_ids(db, only_selected_centers=True, kinds=kinds)
    if not ids:
        raise HTTPException(404, "No hay fuentes activas de ese tipo en los centros marcados.")
    ok, msg = dispatch_collection(ids, force)
    if not ok:
        raise HTTPException(503, msg)
    for s in db.scalars(select(Source).where(Source.id.in_(ids))).all():
        s.last_status = "queued"
    db.commit()
    return {"queued": len(ids), "message": msg}
