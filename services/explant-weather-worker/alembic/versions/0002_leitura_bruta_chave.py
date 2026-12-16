"""leitura_bruta_aux: chave de leitura e unicidade (fonte, codigo, instante, chave)

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"

DDL = [
    "ALTER TABLE clima.leitura_bruta_aux ADD COLUMN chave text NOT NULL DEFAULT ''",
    "DROP INDEX clima.leitura_bruta_aux_chave_idx",
    "CREATE UNIQUE INDEX leitura_bruta_aux_unica ON clima.leitura_bruta_aux (fonte, codigo, instante, chave)",
]


def upgrade() -> None:
    con = op.get_bind()
    for cmd in DDL:
        con.exec_driver_sql(cmd)


def downgrade() -> None:
    con = op.get_bind()
    con.exec_driver_sql("DROP INDEX clima.leitura_bruta_aux_unica")
    con.exec_driver_sql("ALTER TABLE clima.leitura_bruta_aux DROP COLUMN chave")
    con.exec_driver_sql("CREATE INDEX leitura_bruta_aux_chave_idx ON clima.leitura_bruta_aux (fonte, codigo, instante)")
