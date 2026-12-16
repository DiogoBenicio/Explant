"""Migração do weather-worker (trilha própria em clima.alembic_version): a conexão vem de `config.attributes["connection"]`."""
from alembic import context

con = context.config.attributes["connection"]
# a tabela de versão vive em `clima`, que precisa existir antes do Alembic registrar a revisão
con.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS clima")
context.configure(connection=con, target_metadata=None, version_table_schema="clima")
with context.begin_transaction():
    context.run_migrations()
