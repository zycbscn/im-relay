from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Media, new_id
from ..security import require_agent_or_admin
from ..ws_manager import manager

router = APIRouter(prefix="/v1/media", dependencies=[Depends(require_agent_or_admin)])


@router.post("")
async def upload_media(
    file: UploadFile = File(...),
    client_uid: str = Form(...),
    kind: str = Form(default="file"),
    session: Session = Depends(get_db),
) -> dict:
    data = await file.read()
    if len(data) > settings.media_max_bytes:
        raise HTTPException(status_code=413, detail="media_too_large")
    digest = hashlib.sha256(data).hexdigest()
    media_id = new_id("med")
    suffix = Path(file.filename or "").suffix[:16]
    target = settings.media_dir / f"{media_id}{suffix}"
    target.write_bytes(data)
    record = Media(
        media_id=media_id,
        client_uid=client_uid,
        filename=file.filename or target.name,
        content_type=file.content_type or "application/octet-stream",
        size=len(data),
        sha256=digest,
        kind=kind,
    )
    session.add(record)
    session.flush()
    return {
        "media_id": media_id,
        "filename": record.filename,
        "content_type": record.content_type,
        "size": len(data),
        "sha256": digest,
    }


@router.get("/{media_id}")
def download_media(media_id: str, session: Session = Depends(get_db)) -> FileResponse:
    record = session.get(Media, media_id)
    if record is None:
        raise HTTPException(status_code=404, detail="media_not_found")
    suffix = Path(record.filename).suffix[:16]
    path = settings.media_dir / f"{media_id}{suffix}"
    if not path.exists():
        raise HTTPException(status_code=410, detail="media_file_missing")
    return FileResponse(path, filename=record.filename, media_type=record.content_type)


@router.get("")
def list_media(
    client_uid: str = "",
    limit: int = 50,
    session: Session = Depends(get_db),
) -> dict:
    query = session.query(Media).order_by(Media.created_at.desc()).limit(max(1, min(limit, 200)))
    if client_uid:
        query = query.filter(Media.client_uid == client_uid)
    items = [
        {
            "media_id": item.media_id,
            "filename": item.filename,
            "content_type": item.content_type,
            "size": item.size,
            "kind": item.kind,
            "created_at": item.created_at.isoformat() + "Z",
        }
        for item in query.all()
    ]
    return {"items": items}