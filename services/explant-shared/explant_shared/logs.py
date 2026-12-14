"""Logs JSON do Explant com contexto de mensagem (spec messaging-backbone, cenário "Seguir um pedido")."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

import structlog
from structlog.contextvars import bind_contextvars, bound_contextvars, unbind_contextvars

from .envelope import Envelope

_SERVICO: dict[str, str] = {"servico": "desconhecido"}


def _adicionar_servico(_, __, evento: dict[str, Any]) -> dict[str, Any]:
    evento.setdefault("servico", _SERVICO["servico"])
    return evento


def _renomear_campos(_, __, evento: dict[str, Any]) -> dict[str, Any]:
    if "event" in evento:
        evento["evento"] = evento.pop("event")
    if "level" in evento:
        evento["nivel"] = evento.pop("level")
    return evento


def _timestamp_iso_utc(_, __, evento: dict[str, Any]) -> dict[str, Any]:
    agora = datetime.now(timezone.utc)
    evento["timestamp"] = agora.isoformat()
    return evento


def configurar_logs(servico: str, nivel: str = "INFO") -> None:
    """Configura structlog para emitir uma linha JSON por evento.

    Campos: timestamp (ISO UTC), nivel, servico, evento; mais o contexto
    vinculado por `contexto_mensagem` (message_id, type, correlation_id).
    """
    _SERVICO["servico"] = servico
    minimo = getattr(logging, nivel.upper())
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            _renomear_campos,
            _timestamp_iso_utc,
            _adicionar_servico,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(minimo),
        logger_factory=structlog.PrintLoggerFactory(),
    )


@contextmanager
def contexto_mensagem(envelope: Envelope) -> Iterator[None]:
    """Vincula message_id, type e correlation_id a todo log emitido no bloco."""
    with bound_contextvars(
        message_id=str(envelope.message_id),
        type=envelope.type,
        correlation_id=envelope.correlation_id,
    ):
        yield
