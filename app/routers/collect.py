from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session
from .. import config
from ..database import get_db
from ..models import Source
from ..services.collector import run_collection_many, active_source_ids

router = APIRouter(prefix="/collect", tags=["Recopilación"])


def _check_api_key():
    error = config.provider_error()
    if error:
        raise HTTPException(400, error)


@router.post("", status_code=202)
def collect_all(background: BackgroundTasks, force: bool = False, db: Session = Depends(get_db)):
    """Recopila TODAS las fuentes activas en segundo plano."""
    _check_api_key()
    ids = active_source_ids(db)
    for sid in ids:
        db.get(Source, sid).last_status = "queued"
    db.commit()
    background.add_task(run_collection_many, ids, force)
    return {"queued": len(ids)}


@router.post("/{source_id}", status_code=202)
def collect_one(source_id: int, background: BackgroundTasks, force: bool = False, db: Session = Depends(get_db)):
    """Recopila una fuente concreta. Consulta el resultado en GET /sources."""
    _check_api_key()
    source = db.get(Source, source_id)
    if not source:
        raise HTTPException(404, "Fuente no encontrada")
    source.last_status = "queued"
    db.commit()
    background.add_task(run_collection_many, [source_id], force)
    return {"queued": 1}
