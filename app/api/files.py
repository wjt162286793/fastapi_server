import hashlib
import json
import uuid
from datetime import datetime
from pathlib import Path

import aiofiles
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import request_data
from app.config import settings
from app.core.auth import AuthFailure, authenticate, auth_dependency
from app.core.db import execute, fetch_one, get_db


router = APIRouter()
MAX_SIZE = max(1, settings.upload_max_size_mb) * 1024 * 1024
SAFE_ID_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")


def safe_upload_id(value: str) -> str | None:
    value = (value or "").strip()
    if not value or Path(value).name != value or any(c not in SAFE_ID_CHARS for c in value):
        return None
    return value


async def ensure_file_owner_schema(db: AsyncSession):
    await execute(db, """CREATE TABLE IF NOT EXISTS bigdata_file_owners (
        owner_id VARCHAR(80) NOT NULL,file_hash VARCHAR(64) NOT NULL,tus_id VARCHAR(255) NOT NULL,
        created_at DATETIME,PRIMARY KEY(owner_id,file_hash),KEY idx_bigdata_file_owner_tus (tus_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    await execute(db, """CREATE TABLE IF NOT EXISTS bigdata_upload_owners (
        upload_id VARCHAR(255) PRIMARY KEY,owner_id VARCHAR(80) NOT NULL,created_at DATETIME,
        KEY idx_bigdata_upload_owner (owner_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


async def claim_upload_id(db: AsyncSession, upload_id: str, owner_id: str):
    row = await fetch_one(db, "SELECT owner_id FROM bigdata_upload_owners WHERE upload_id = ?", [upload_id])
    if row and str(row["owner_id"]) != owner_id:
        return False
    if not row:
        await execute(db, "INSERT INTO bigdata_upload_owners (upload_id,owner_id,created_at) VALUES (?,?,NOW())", [upload_id, owner_id])
    return True


async def bind_file_owner(db: AsyncSession, owner_id: str, file_hash: str, tus_id: str):
    await execute(db, """INSERT INTO bigdata_file_owners (owner_id,file_hash,tus_id,created_at)
        VALUES (?,?,?,NOW()) ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id)""", [owner_id, file_hash, tus_id])


@router.get("/internal/auth-check")
async def check_tusd_request_auth(request: Request, db: AsyncSession = Depends(get_db)):
    try:
        await authenticate(request.headers.get("authorization"), db, "bigdata")
        return Response(status_code=204)
    except AuthFailure as exc:
        return Response(status_code=403 if exc.code == 7006 else 401)


@router.post("/internal/pre-create")
async def authorize_tusd_upload(request: Request, db: AsyncSession = Depends(get_db)):
    hook_payload = {}
    try:
        hook_payload = await request.json()
    except (ValueError, AttributeError):
        pass
    if not isinstance(hook_payload, dict):
        hook_payload = {}
    hook_event = hook_payload.get("Event") or {}
    if not isinstance(hook_event, dict):
        hook_event = {}
    hook_request = hook_event.get("HTTPRequest") or {}
    if not isinstance(hook_request, dict):
        hook_request = {}
    hook_headers = hook_request.get("Header") or {}
    if not isinstance(hook_headers, dict):
        hook_headers = {}
    authorization = request.headers.get("authorization")
    if not authorization:
        authorization = next(
            (value for key, values in hook_headers.items() if key.lower() == "authorization"
             for value in (values if isinstance(values, list) else [values])),
            None,
        )
    try:
        await authenticate(authorization, db, "bigdata")
        return JSONResponse(content={})
    except AuthFailure as exc:
        status_code = 403 if exc.code == 7006 else 401
        hook_response = {
            "HTTPResponse": {
                "StatusCode": status_code,
                "Body": json.dumps({"code": exc.code, "msg": exc.message}, ensure_ascii=False),
                "Header": {"Content-Type": "application/json"},
            }
        }
        hook_type = hook_payload.get("Type")
        if hook_type == "pre-create":
            hook_response["RejectUpload"] = True
        elif hook_type == "post-receive":
            hook_response["StopUpload"] = True
        return JSONResponse(
            content=hook_response
        )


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
    auth=Depends(auth_dependency("bigdata")),
    db: AsyncSession = Depends(get_db),
):
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    await ensure_file_owner_schema(db)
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
        file_hash = digest.hexdigest()
        extension = (extension or "").strip()
        if extension.lower() in {"undefined", "null"}:
            extension = ""
        extension = extension or Path(stored_name).suffix.lstrip(".") or Path(original_name).suffix.lstrip(".")
        existing = await fetch_one(db, "SELECT hash,tus_id FROM file_table WHERE hash = ? LIMIT 1", [file_hash])
        if existing and existing.get("tus_id") and existing["tus_id"] != upload_id:
            destination.unlink(missing_ok=True)
            await bind_file_owner(db, str(auth[0]["id"]), file_hash, str(existing["tus_id"]))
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
        await bind_file_owner(db, str(auth[0]["id"]), file_hash, upload_id)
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


@router.post("/upload-chunk")
async def upload_chunk(
    upload_id: str = Form(...),
    chunk_index: int = Form(...),
    total_chunks: int = Form(...),
    filename: str = Form(default=""),
    chunk: UploadFile = File(...),
    auth=Depends(auth_dependency("bigdata")),
    db: AsyncSession = Depends(get_db),
):
    """Append a single chunk to the in-progress upload file (native chunked upload)."""
    safe_id = safe_upload_id(upload_id)
    if not safe_id:
        return JSONResponse(status_code=400, content={"code": 7001, "msg": "invalid upload_id"})
    if total_chunks < 1 or chunk_index < 0 or chunk_index >= total_chunks:
        return JSONResponse(status_code=400, content={"code": 7001, "msg": "invalid chunk index"})

    await ensure_file_owner_schema(db)
    if not await claim_upload_id(db, safe_id, str(auth[0]["id"])):
        return JSONResponse(status_code=403, content={"code": 7006, "msg": "upload belongs to another user"})
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    await ensure_file_owner_schema(db)
    upload_owner = await fetch_one(db, "SELECT owner_id FROM bigdata_upload_owners WHERE upload_id = ?", [safe_id])
    if not upload_owner or str(upload_owner["owner_id"]) != str(auth[0]["id"]):
        return JSONResponse(status_code=403, content={"code": 7006, "msg": "upload session not found"})
    part_path = settings.upload_dir / f"{safe_id}.part"

    # Reject if the accumulated file already exceeds the max size.
    if part_path.is_file() and part_path.stat().st_size > MAX_SIZE:
        return JSONResponse(status_code=413, content={"code": 413, "msg": "file too large"})

    data = await chunk.read()
    try:
        async with aiofiles.open(part_path, "ab") as output:
            await output.write(data)
    except OSError:
        return JSONResponse(status_code=500, content={"code": 500, "msg": "write chunk failed"})
    finally:
        await chunk.close()

    if part_path.is_file() and part_path.stat().st_size > MAX_SIZE:
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        return JSONResponse(status_code=413, content={"code": 413, "msg": "file too large"})

    return {"code": 200, "msg": "success", "data": {"upload_id": safe_id, "chunk_index": chunk_index}}


@router.post("/complete-upload")
async def complete_upload(
    request: Request,
    auth=Depends(auth_dependency("bigdata")),
    db: AsyncSession = Depends(get_db),
):
    """Finalize a chunked upload: compute hash, store metadata, register in DB, dedupe."""
    body = await request_data(request)
    safe_id = safe_upload_id(str(body.get("upload_id") or ""))
    if not safe_id:
        return JSONResponse(status_code=400, content={"code": 7001, "msg": "invalid upload_id"})

    part_path = settings.upload_dir / f"{safe_id}.part"
    final_path = settings.upload_dir / safe_id
    meta_path = settings.upload_dir / f"{safe_id}.json"

    if not part_path.is_file():
        # Already finalized or never started.
        if final_path.is_file():
            row = await fetch_one(db, """SELECT f.* FROM file_table f
                INNER JOIN bigdata_file_owners o ON o.file_hash=f.hash
                WHERE f.tus_id = ? AND o.owner_id = ? LIMIT 1""", [safe_id, auth[0]["id"]])
            if row:
                return {"code": 200, "msg": "success", "data": {**row, "duplicate": False}}
        return JSONResponse(status_code=404, content={"code": 404, "msg": "upload not found"})

    size = part_path.stat().st_size
    if size <= 0 or size > MAX_SIZE:
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        return JSONResponse(status_code=413 if size > MAX_SIZE else 400, content={"code": 413 if size > MAX_SIZE else 7001, "msg": "invalid file size"})

    digest = hashlib.sha256()
    try:
        async with aiofiles.open(part_path, "rb") as src:
            while data := await src.read(1024 * 1024):
                digest.update(data)
    except OSError:
        return JSONResponse(status_code=500, content={"code": 500, "msg": "hash failed"})

    file_hash = digest.hexdigest()
    original_name = str(body.get("filename") or body.get("name") or safe_id).strip()
    stored_name = Path(original_name).name or safe_id
    extension = str(body.get("extension") or "").strip()
    if extension.lower() in {"undefined", "null"}:
        extension = ""
    extension = extension or Path(stored_name).suffix.lstrip(".")

    # Deduplicate by content hash.
    existing = await fetch_one(db, "SELECT * FROM file_table WHERE hash = ? LIMIT 1", [file_hash])
    if existing and str(existing.get("tus_id") or "") != safe_id:
        existing_tus_id = str(existing.get("tus_id") or "")
        existing_path = settings.upload_dir / existing_tus_id if existing_tus_id else None
        if existing_path and existing_path.is_file():
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
            await bind_file_owner(db, str(auth[0]["id"]), file_hash, existing_tus_id)
            await execute(db, "DELETE FROM bigdata_upload_owners WHERE upload_id = ?", [safe_id])
            return {"code": 200, "msg": "success", "data": {**existing, "duplicate": True}}

    # Move part file to final location and write a small metadata sidecar.
    try:
        if final_path.exists():
            final_path.unlink(missing_ok=True)
        part_path.rename(final_path)
        meta_path.write_text(
            json.dumps({"name": stored_name, "size": size, "extension": extension}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        try:
            part_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)
        except OSError:
            pass
        return JSONResponse(status_code=500, content={"code": 500, "msg": "finalize failed"})

    created_at = datetime.fromtimestamp(final_path.stat().st_mtime)
    try:
        await execute(
            db,
            """INSERT INTO file_table (hash,tus_id,name,extension,size,time) VALUES (?,?,?,?,?,?)
               ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id),name=VALUES(name),
               extension=VALUES(extension),size=VALUES(size),time=VALUES(time)""",
            [file_hash, safe_id, stored_name, extension, size, created_at],
        )
        await bind_file_owner(db, str(auth[0]["id"]), file_hash, safe_id)
        await execute(db, "DELETE FROM bigdata_upload_owners WHERE upload_id = ?", [safe_id])
    except Exception:
        await db.rollback()
        try:
            final_path.unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)
        except OSError:
            pass
        return JSONResponse(status_code=500, content={"code": 500, "msg": "db error"})

    saved = await fetch_one(db, "SELECT * FROM file_table WHERE hash = ? LIMIT 1", [file_hash])
    return {"code": 200, "msg": "success", "data": {**(saved or {}), "duplicate": False}}


async def uploaded_file_response(tus_id: str, owner_id: str, db: AsyncSession):
    await ensure_file_owner_schema(db)
    safe_id = safe_upload_id(tus_id)
    if not safe_id:
        return JSONResponse(status_code=404, content={"code": 404, "msg": "file not found"})
    row = await fetch_one(db, """SELECT f.name FROM file_table f
        INNER JOIN bigdata_file_owners o ON o.file_hash=f.hash
        WHERE f.tus_id = ? AND o.owner_id = ? LIMIT 1""", [safe_id, owner_id])
    file_path = settings.upload_dir / safe_id
    if not row or not file_path.is_file():
        return JSONResponse(status_code=404, content={"code": 404, "msg": "file not found"})
    return FileResponse(file_path, filename=Path(str(row.get("name") or safe_id)).name)


@router.get("/download/{tus_id}")
async def download_uploaded_file(
    tus_id: str,
    auth=Depends(auth_dependency("bigdata")),
    db: AsyncSession = Depends(get_db),
):
    await ensure_file_owner_schema(db)
    return await uploaded_file_response(tus_id, str(auth[0]["id"]), db)


@router.post("/download/{tus_id}")
async def download_uploaded_file_form(
    tus_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    token = str(body.get("token") or "").strip()
    auth = await authenticate(f"Bearer {token}" if token else None, db, "bigdata")
    return await uploaded_file_response(tus_id, str(auth[0]["id"]), db)
