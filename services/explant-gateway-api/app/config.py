"""Configuração do gateway, lida do ambiente."""
import os

SERVICO = "explant-gateway-api"
SCHEMA = "gateway"
EXCHANGE_EVENTS = "explant.events"
EXCHANGE_COMMANDS = "explant.commands"
TABELA_PEDIDO = "gateway.simulacao_pedido"  # recibo do pedido (D4)
TABELA_SIMULACAO = "leitura.simulacao"  # criada pelo projector; o gateway só lê
FOLGA_SAGA_S = 30  # o recibo vale SIMULATION_SAGA_TIMEOUT_S + 30 s (D4)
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


def saga_timeout_s() -> float:
    return float(os.environ.get("SIMULATION_SAGA_TIMEOUT_S", "180"))


def sse_max_conexoes() -> int:
    return int(os.environ.get("SIMULATION_SSE_MAX_CONEXOES", "200"))


def max_em_andamento_por_ip() -> int:
    return int(os.environ.get("SIMULATION_MAX_EM_ANDAMENTO_POR_IP", "3"))
