"""Migração Alembic do schema `gateway`, executada na subida."""
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine


def _upgrade(conexao) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    cfg.attributes["connection"] = conexao
    command.upgrade(cfg, "head")


async def migrar(engine: AsyncEngine) -> None:
    async with engine.begin() as con:
        await con.run_sync(_upgrade)
