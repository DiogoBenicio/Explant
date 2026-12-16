"""Configuração do gateway, lida do ambiente."""
import os

SERVICO = "explant-gateway-api"
SCHEMA = "gateway"
EXCHANGE_EVENTS = "explant.events"
TABELA_PINGS = "leitura.pings"  # criada pelo projector; o gateway só lê
ESPERA_PIPELINE_S = 10.0
SONDA_PIPELINE_S = 0.05
STATEMENT_TIMEOUT = "2s"  # limite por consulta das rotas de clima (design D8)


def dsn() -> str:
    return os.environ["EXPLANT_DATABASE_DSN"]


def broker_url() -> str:
    return os.environ["EXPLANT_BROKER_URL"]


def teste_sse_ativo() -> bool:
    return os.environ.get("EXPLANT_TESTE_SSE", "false").strip().lower() == "true"


def api_docs_ativo() -> bool:
    return os.environ.get("EXPLANT_API_DOCS", "false").strip().lower() == "true"
