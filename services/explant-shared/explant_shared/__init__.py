"""Código compartilhado entre os serviços do Explant: envelope, catálogo, outbox/inbox, broker e logs."""
from .envelope import Envelope
from .contratos import (
    CATALOGO,
    ErroContrato,
    PayloadInvalido,
    TipoDesconhecido,
    VersaoNaoSuportada,
    validar,
)
from .logs import configurar_logs, contexto_mensagem
from .outbox import criar_outbox, gravar_na_outbox
from .inbox import ddl_inbox
from .relay import Relay
from .publicador import Publicador
from .topologia import Fila, canal_padrao, declarar_topologia, parse_atrasos
from .consumidor import Consumidor, iniciar
from .limpeza import limpar

__all__ = [
    "Envelope", "CATALOGO", "ErroContrato", "PayloadInvalido",
    "TipoDesconhecido", "VersaoNaoSuportada", "validar",
    "configurar_logs", "contexto_mensagem",
    "criar_outbox", "gravar_na_outbox", "ddl_inbox",
    "Relay", "Publicador",
    "Fila", "canal_padrao", "declarar_topologia", "parse_atrasos",
    "Consumidor", "iniciar", "limpar",
]
