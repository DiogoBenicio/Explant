"""schema clima: fonte, estacao, observacao (particionada por mês), tabelas auxiliares e outbox

Revision ID: 0001
Revises:
"""
from alembic import op

from explant_shared.outbox import ddl_outbox

revision = "0001"
down_revision = None

# O DDL roda via exec_driver_sql: o plpgsql tem ':=' e '%', que o text() do SQLAlchemy interpretaria.
FUNCAO_PARTICAO = """
CREATE OR REPLACE FUNCTION clima.criar_particao(mes date) RETURNS text
LANGUAGE plpgsql AS $fn$
DECLARE
    ini date := date_trunc('month', mes)::date;
    fim date := (date_trunc('month', mes) + interval '1 month')::date;
    nome text := 'observacao_p' || to_char(ini, 'YYYYMM');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS clima.%I PARTITION OF clima.observacao FOR VALUES FROM (%L) TO (%L)',
        nome, to_char(ini, 'YYYY-MM-DD') || ' 00:00:00+00', to_char(fim, 'YYYY-MM-DD') || ' 00:00:00+00');
    RETURN nome;
END
$fn$
"""

FUNCAO_ANTECIPADAS = """
CREATE OR REPLACE FUNCTION clima.criar_particoes_antecipadas(a_frente integer DEFAULT 2) RETURNS integer
LANGUAGE plpgsql AS $fn$
DECLARE
    base date := date_trunc('month', now() AT TIME ZONE 'UTC')::date;
BEGIN
    FOR i IN 0..a_frente LOOP
        PERFORM clima.criar_particao((base + make_interval(months => i))::date);
    END LOOP;
    RETURN a_frente + 1;
END
$fn$
"""

DDL = [
    "CREATE SCHEMA IF NOT EXISTS clima",
    """CREATE TABLE clima.fonte (
        id text PRIMARY KEY,
        nome text NOT NULL,
        habilitada boolean NOT NULL DEFAULT true,
        atualizado_em timestamptz NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE clima.estacao (
        fonte text NOT NULL,
        codigo text NOT NULL,
        nome text NOT NULL,
        lat double precision,
        lon double precision,
        tipo text,
        municipio text,
        uf text,
        metadados jsonb NOT NULL DEFAULT '{}'::jsonb,
        atualizado_em timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (fonte, codigo)
    )""",
    """CREATE TABLE clima.observacao (
        fonte text NOT NULL,
        codigo text NOT NULL,
        hora_utc timestamptz NOT NULL,
        chuva_mm double precision,
        temperatura_c double precision,
        umidade_pct double precision,
        pressao_hpa double precision,
        vento_ms double precision,
        vento_dir_graus double precision,
        radiacao_mj_m2 double precision,
        nivel_cm double precision,
        vazao_m3s double precision,
        qualidade text NOT NULL DEFAULT 'ok' CHECK (qualidade IN ('ok', 'suspeita')),
        completa boolean NOT NULL DEFAULT false,
        recebido_em timestamptz NOT NULL DEFAULT now(),
        hash text NOT NULL,
        PRIMARY KEY (fonte, codigo, hora_utc)
    ) PARTITION BY RANGE (hora_utc)""",
    "CREATE INDEX observacao_hora_idx ON clima.observacao (hora_utc)",
    """CREATE TABLE clima.leitura_bruta_aux (
        id bigserial PRIMARY KEY,
        fonte text NOT NULL,
        codigo text NOT NULL,
        instante timestamptz NOT NULL,
        valores jsonb NOT NULL,
        acumulado_60min boolean NOT NULL DEFAULT false,
        recebido_em timestamptz NOT NULL DEFAULT now()
    )""",
    "CREATE INDEX leitura_bruta_aux_chave_idx ON clima.leitura_bruta_aux (fonte, codigo, instante)",
    "CREATE INDEX leitura_bruta_aux_recebido_idx ON clima.leitura_bruta_aux (recebido_em)",
    """CREATE TABLE clima.coleta_execucao (
        id bigserial PRIMARY KEY,
        fonte text NOT NULL,
        inicio timestamptz NOT NULL,
        fim timestamptz,
        janela_inicio timestamptz,
        janela_fim timestamptz,
        status text NOT NULL DEFAULT 'em_andamento',
        requisicoes integer NOT NULL DEFAULT 0,
        gravadas integer NOT NULL DEFAULT 0,
        erros integer NOT NULL DEFAULT 0,
        erro text
    )""",
    "CREATE INDEX coleta_execucao_fonte_inicio_idx ON clima.coleta_execucao (fonte, inicio DESC)",
    """CREATE TABLE clima.fonte_estado (
        fonte text PRIMARY KEY,
        falhas_consecutivas integer NOT NULL DEFAULT 0,
        pausa_ate timestamptz,
        cursor jsonb NOT NULL DEFAULT '{}'::jsonb,
        ultimo_sucesso timestamptz,
        status text NOT NULL DEFAULT 'desconhecido',
        atualizado_em timestamptz NOT NULL DEFAULT now()
    )""",
]


def upgrade() -> None:
    con = op.get_bind()
    for cmd in DDL:
        con.exec_driver_sql(cmd)
    for cmd in ddl_outbox("clima"):
        con.exec_driver_sql(cmd)
    con.exec_driver_sql(FUNCAO_PARTICAO)
    con.exec_driver_sql(FUNCAO_ANTECIPADAS)
    con.exec_driver_sql("SELECT clima.criar_particoes_antecipadas(2)")


def downgrade() -> None:
    con = op.get_bind()
    con.exec_driver_sql("DROP SCHEMA clima CASCADE")
