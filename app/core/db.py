from contextlib import asynccontextmanager
from collections.abc import AsyncIterator, Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings


engine = create_async_engine(settings.database_url, pool_pre_ping=True, pool_recycle=1800)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


def _statement(sql: str, params: Sequence[Any]) -> tuple[str, dict[str, Any]]:
    values: dict[str, Any] = {}
    parts = sql.split("?")
    if len(parts) - 1 != len(params):
        raise ValueError("SQL parameter count does not match")
    statement = parts[0]
    for index, value in enumerate(params):
        key = f"p{index}"
        values[key] = value
        statement += f":{key}{parts[index + 1]}"
    return statement, values


async def fetch_all(db: AsyncSession, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    statement, values = _statement(sql, params)
    result = await db.execute(text(statement), values)
    return [dict(row) for row in result.mappings().all()]


async def fetch_one(db: AsyncSession, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
    rows = await fetch_all(db, sql, params)
    return rows[0] if rows else None


async def execute(db: AsyncSession, sql: str, params: Sequence[Any] = ()) -> int:
    statement, values = _statement(sql, params)
    result = await db.execute(text(statement), values)
    if not db.info.get("atomic_write"):
        await db.commit()
    return result.rowcount or 0


@asynccontextmanager
async def atomic_write(db: AsyncSession):
    """Group writes on the request session, including an existing auth transaction."""
    if db.info.get("atomic_write"):
        yield
        return
    db.info["atomic_write"] = True
    try:
        yield
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    finally:
        db.info.pop("atomic_write", None)
