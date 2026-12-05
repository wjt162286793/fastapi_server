import hashlib
import uuid
from pathlib import Path

import aiofiles
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.db import execute, fetch_one, get_db


router = APIRouter()
MAX_SIZE = max(1, settings.upload_max_size_mb) * 1024 * 1024


@router.get("/health")
async def upload_health():
    return {"status": "OK", "uploadDir": str(settings.upload_dir), "maxSize": MAX_SIZE}


@router.post("/upload")
async def upload_file(
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
    filename: str | None = Form(default=None),
    extension: str | None = Form(default=None),
    hash: str | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
):
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    upload_id = str(uuid.uuid4())
    destination = settings.upload_dir / upload_id
    digest = hashlib.sha256()
    size = 0
    try:
        async with aiofiles.open(destination, "wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_SIZE:
                    await output.close()
                    destination.unlink(missing_ok=True)
                    return JSONResponse(status_code=413, content={"code": 413, "msg": "file too large"})
                digest.update(chunk)
                await output.write(chunk)
        original_name = Path(file.filename or upload_id).name
        stored_name = name or filename or original_name or upload_id
        supplied_hash = (hash or "").strip()
        file_hash = supplied_hash if len(supplied_hash) == 64 and all(ch in "0123456789abcdefABCDEF" for ch in supplied_hash) else digest.hexdigest()
        extension = (extension or "").strip()
        if extension.lower() in {"undefined", "null"}:
            extension = ""
        extension = extension or Path(stored_name).suffix.lstrip(".") or Path(original_name).suffix.lstrip(".")
        existing = await fetch_one(db, "SELECT hash,tus_id FROM file_table WHERE hash = ? LIMIT 1", [file_hash])
        if existing and existing.get("tus_id") and existing["tus_id"] != upload_id:
            destination.unlink(missing_ok=True)
            return {
                "code": 200, "msg": "success",
                "data": {"existed": True, "hash": file_hash, "tus_id": existing["tus_id"]},
            }
        await execute(
            db,
            """INSERT INTO file_table (hash,tus_id,name,extension,size,time) VALUES (?,?,?,?,?,NOW())
               ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id),name=VALUES(name),
               extension=VALUES(extension),size=VALUES(size),time=VALUES(time)""",
            [file_hash, upload_id, stored_name, extension, size],
        )
        return {
            "code": 200,
            "msg": "success",
            "data": {
                "hash": file_hash, "tus_id": upload_id, "name": stored_name,
                "extension": extension, "size": size,
            },
        }
    except Exception:
        await db.rollback()
        destination.unlink(missing_ok=True)
        return JSONResponse(status_code=500, content={"code": 500, "msg": "db error"})
    finally:
        await file.close()
