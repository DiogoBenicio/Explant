"""Migração do climate-worker (trilha própria em climate.alembic_version): a conexão vem de `config.attributes["connection"]`."""
from alembic import context

con = context.config.attributes["connection"]
# o schema `climate` já existe (init do banco); o papel não pode criar schemas
context.configure(connection=con, target_metadata=None, version_table_schema="climate")
with context.begin_transaction():
    context.run_migrations()
