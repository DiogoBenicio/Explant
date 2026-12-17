"""Roda o Alembic (head) na subida, antes de consumir."""
from __future__ import annotations

import pathlib

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def _upgrade(con) -> None:
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "alembic"))
    cfg.attributes["connection"] = con
    command.upgrade(cfg, "head")


async def migrar(engine: AsyncEngine) -> None:
    async with engine.begin() as con:
        await con.run_sync(_upgrade)
