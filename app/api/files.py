import hashlib
import os
from contextlib import nullcontext
import json
import uuid
from pathlib import Path

import aiofiles
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import request_data
from app.config import settings
from app.core.auth import AuthFailure, authenticate, auth_dependency
from app.core.db import atomic_write, execute, fetch_one, get_db


router = APIRouter()
MAX_SIZE = max(1, settings.upload_max_size_mb) * 1024 * 1024
SAFE_ID_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")


def safe_upload_id(value: str) -> str | None:
    value = (value or "").strip()
    if not value or len(value) > 120 or Path(value).name != value or any(c not in SAFE_ID_CHARS for c in value):
        return None
    return value


async def ensure_file_owner_schema(db: AsyncSession):
    await execute(db, """CREATE TABLE IF NOT EXISTS file_table (
        hash VARCHAR(64) PRIMARY KEY,tus_id VARCHAR(255),name VARCHAR(255),extension VARCHAR(40),
        size BIGINT DEFAULT 0,time DATETIME,KEY idx_bigdata_file_tus (tus_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    await execute(db, """CREATE TABLE IF NOT EXISTS bigdata_file_owners (
        owner_id VARCHAR(80) NOT NULL,file_hash VARCHAR(64) NOT NULL,tus_id VARCHAR(255) NOT NULL,
        created_at DATETIME,PRIMARY KEY(owner_id,file_hash),KEY idx_bigdata_file_owner_tus (tus_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    await execute(db, """CREATE TABLE IF NOT EXISTS bigdata_upload_owners (
        upload_id VARCHAR(255) PRIMARY KEY,owner_id VARCHAR(80) NOT NULL,created_at DATETIME,
        KEY idx_bigdata_upload_owner (owner_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


async def claim_upload_id(db: AsyncSession, upload_id: str, owner_id: str):
    await execute(db, "INSERT IGNORE INTO bigdata_upload_owners (upload_id,owner_id,created_at) VALUES (?,?,NOW())", [upload_id, owner_id])
    row = await fetch_one(db, "SELECT owner_id,result_hash FROM bigdata_upload_owners WHERE upload_id = ? FOR UPDATE", [upload_id])
    return bool(row and str(row["owner_id"]) == owner_id and not row.get("result_hash"))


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
        user = await authenticate(authorization, db, "bigdata")
        if hook_payload.get("Type") == "pre-create" and user:
            upload_id = uuid.uuid4().hex
            if not await claim_upload_id(db, upload_id, str(user[0]["id"])):
                return JSONResponse(content={"RejectUpload": True})
            return JSONResponse(content={"ChangeFileInfo": {"ID": upload_id}})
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
    return {"status": "OK", "maxSize": MAX_SIZE}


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
        async with atomic_write(db):
            existing = await fetch_one(db, "SELECT hash,tus_id FROM file_table WHERE hash = ? LIMIT 1 FOR UPDATE", [file_hash])
            if existing and existing.get("tus_id") and (settings.upload_dir / existing["tus_id"]).is_file():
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

    root = settings.upload_dir
    if total_chunks > 10000:
        return upload_error(422, "分片过多")
    if not await claim_upload_id(db, safe_id, str(auth[0]["id"])):
        return upload_error(403, "上传会话不属于当前用户")
    if (root / safe_id).exists():
        return upload_error(409, "文件已完成")
    parts = root / f"{safe_id}.chunks"
    parts.mkdir(parents=True, exist_ok=True)
    manifest = parts / "manifest.json"
    meta = {"count": total_chunks, "name": filename}
    if manifest.exists():
        if json.loads(manifest.read_text(encoding="utf-8")) != meta:
            return upload_error(409, "分片与原上传不匹配")
    else:
        manifest.write_text(json.dumps(meta), encoding="utf-8")
    target = parts / f"{chunk_index}.part"
    temporary = parts / f"{uuid.uuid4().hex}.tmp"
    size = 0
    digest = hashlib.sha256()
    try:
        async with aiofiles.open(temporary, "xb") as output:
            while data := await chunk.read(1024 * 1024):
                size += len(data)
                if size > min(MAX_SIZE, 8 * 1024 * 1024):
                    return upload_error(413, "单片大小超过限制")
                digest.update(data)
                await output.write(data)
        if size == 0:
            return upload_error(422, "空分片")
        if target.exists():
            if await disk_hash(target) != digest.hexdigest():
                return upload_error(409, "相同片号的内容不一致")
        elif sum(item.stat().st_size for item in parts.glob("*.part")) + size > MAX_SIZE:
            return upload_error(413, "文件大小超过限制")
        else:
            temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
        await chunk.close()
    return {"code": 200, "msg": "success", "data": {"upload_id": safe_id, "chunk_index": chunk_index}}


def upload_error(code: int, message: str):
    return JSONResponse(status_code=code, content={"code": code, "msg": message})


async def disk_hash(path: Path):
    digest = hashlib.sha256()
    async with aiofiles.open(path, "rb") as src:
        while block := await src.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


@router.post("/complete-upload")
async def complete_upload(
    request: Request,
    auth=Depends(auth_dependency("bigdata")),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    uid = safe_upload_id(str(body.get("upload_id") or ""))
    size = body.get("total_size")
    if not uid or type(size) is not int or not 0 < size <= MAX_SIZE:
        return upload_error(422, "上传编号或文件大小无效")
    owner = str(auth[0]["id"])
    root = settings.upload_dir
    parts, final = root / f"{uid}.chunks", root / uid
    manifest = parts / "manifest.json"
    session = await fetch_one(db, "SELECT owner_id,result_hash FROM bigdata_upload_owners WHERE upload_id=? FOR UPDATE", [uid])
    if not session or str(session["owner_id"]) != owner:
        return upload_error(403, "上传会话无效")
    if session.get("result_hash") or not manifest.is_file() or final.exists():
        saved = await fetch_one(db, """SELECT f.* FROM file_table f JOIN bigdata_file_owners o ON f.hash=o.file_hash
            WHERE f.hash=? AND o.owner_id=?""", [session.get("result_hash"), owner])
        if saved and (root / saved["tus_id"]).is_file() and saved["size"] == size:
            return {"code": 200, "data": {**saved, "duplicate": True}}
        return upload_error(409, "请重新选择文件上传")
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    chunks = [parts / f"{i}.part" for i in range(meta["count"])]
    if not all(x.is_file() for x in chunks) or sum(x.stat().st_size for x in chunks) != size:
        return upload_error(409, "文件大小不匹配或分片不完整")
    name = Path(str(meta["name"] or body.get("filename") or uid)).name
    extension = Path(name).suffix.lstrip(".")
    temporary = parts / "merged.tmp"
    digest = hashlib.sha256()
    created = False
    try:
        async with aiofiles.open(temporary, "wb") as output:
            for path in chunks:
                async with aiofiles.open(path, "rb") as src:
                    while data := await src.read(1024 * 1024):
                        digest.update(data)
                        await output.write(data)
        file_hash = digest.hexdigest()
        async with atomic_write(db) if db is not None else nullcontext():
            existing = await fetch_one(db, "SELECT * FROM file_table WHERE hash=? FOR UPDATE", [file_hash])
            duplicate = bool(existing and (root / existing["tus_id"]).is_file())
            if duplicate:
                record = existing
            else:
                os.link(temporary, final)
                created = True
                record = dict(hash=file_hash, tus_id=uid, name=name, extension=extension, size=size)
                await execute(db, """INSERT INTO file_table (hash,tus_id,name,extension,size,time)
                    VALUES (?,?,?,?,?,NOW()) ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id),
                    name=VALUES(name),extension=VALUES(extension),size=VALUES(size),time=VALUES(time)""",
                    [file_hash, uid, name, extension, size])
            await bind_file_owner(db, owner, file_hash, record["tus_id"])
            await execute(db, "UPDATE bigdata_upload_owners SET result_hash=? WHERE upload_id=? AND owner_id=?",
                          [file_hash, uid, owner])
    except BaseException:
        if created:
            final.unlink(missing_ok=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)
    for path in [*chunks, manifest]:
        path.unlink(missing_ok=True)
    parts.rmdir()
    return {"code": 200, "msg": "success", "data": {**record, "duplicate": duplicate}}


async def uploaded_file_response(tus_id: str, owner_id: str, db: AsyncSession):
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
