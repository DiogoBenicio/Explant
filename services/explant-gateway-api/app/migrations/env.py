"""Ambiente do Alembic: usa a conexão síncrona entregue por `migrar` (main.py)."""
from alembic import context

SCHEMA = "gateway"


def run_migrations_online() -> None:
    conexao = context.config.attributes["connection"]
    context.configure(connection=conexao, target_metadata=None, version_table_schema=SCHEMA)
    with context.begin_transaction():
        context.run_migrations()


run_migrations_online()
