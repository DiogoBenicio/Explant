"""Migração do projector (trilha própria): a conexão vem de `config.attributes["connection"]`."""
from alembic import context

con = context.config.attributes["connection"]
context.configure(connection=con, target_metadata=None, version_table_schema="projector")
with context.begin_transaction():
    context.run_migrations()
