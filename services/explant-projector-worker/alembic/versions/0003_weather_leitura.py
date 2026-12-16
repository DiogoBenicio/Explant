"""leitura.estacao, leitura.observacao_horaria e leitura.fonte_saude

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    # Criadas pelo explant_projector (dono de `leitura`): herdam SELECT para gateway e climate
    # pelos default privileges do init. Sem FK de observacao para estacao (ordem não garantida).
    op.execute(
        "CREATE TABLE IF NOT EXISTS leitura.estacao ("
        "fonte text NOT NULL, codigo text NOT NULL, nome text, lat double precision, "
        "lon double precision, tipo text, municipio text, uf text, "
        "metadados jsonb NOT NULL DEFAULT '{}'::jsonb, "
        "occurred_at timestamptz NOT NULL, projetado_em timestamptz NOT NULL DEFAULT now(), "
        "PRIMARY KEY (fonte, codigo))"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS leitura.observacao_horaria ("
        "fonte text NOT NULL, codigo text NOT NULL, hora_utc timestamptz NOT NULL, "
        "chuva_mm double precision, temperatura_c double precision, umidade_pct double precision, "
        "pressao_hpa double precision, vento_ms double precision, vento_dir_graus double precision, "
        "radiacao_mj_m2 double precision, nivel_cm double precision, vazao_m3s double precision, "
        "qualidade text NOT NULL DEFAULT 'ok', completa boolean NOT NULL DEFAULT false, "
        "occurred_at timestamptz NOT NULL, projetado_em timestamptz NOT NULL DEFAULT now(), "
        "PRIMARY KEY (fonte, codigo, hora_utc))"
    )
    op.execute("CREATE INDEX IF NOT EXISTS observacao_horaria_hora_idx ON leitura.observacao_horaria (hora_utc)")
    op.execute(
        "CREATE TABLE IF NOT EXISTS leitura.fonte_saude ("
        "fonte text PRIMARY KEY, nome text, habilitada boolean NOT NULL, status text NOT NULL, "
        "ultimo_sucesso timestamptz, execucao jsonb, "
        "occurred_at timestamptz NOT NULL, atualizado_em timestamptz NOT NULL DEFAULT now())"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS leitura.fonte_saude")
    op.execute("DROP TABLE IF EXISTS leitura.observacao_horaria")
    op.execute("DROP TABLE IF EXISTS leitura.estacao")
