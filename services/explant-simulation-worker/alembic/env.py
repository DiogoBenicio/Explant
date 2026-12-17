"""Migração do simulation-worker (trilha própria em simulacao.alembic_version): a conexão vem de `config.attributes["connection"]`."""
from alembic import context

con = context.config.attributes["connection"]
# o schema `simulacao` já existe (init do banco); o papel não pode criar schemas
context.configure(connection=con, target_metadata=None, version_table_schema="simulacao")
with context.begin_transaction():
    context.run_migrations()
