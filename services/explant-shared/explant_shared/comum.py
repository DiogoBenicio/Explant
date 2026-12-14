"""Utilidades comuns: validação do schema (interpolado em SQL) e motivo de falha sem dados."""
from __future__ import annotations

import re

_IDENT = re.compile(r"[a-z_][a-z0-9_]*")
MAX_IDENT = 63  # limite de identificador do Postgres


def schema_valido(schema: str) -> str:
    """Valida o nome do schema (vai interpolado no SQL; nunca vem de entrada externa).

    `fullmatch` (sem a brecha do `$` com "\\n" final) e no máximo 63 caracteres.
    """
    if not isinstance(schema, str) or len(schema) > MAX_IDENT or not _IDENT.fullmatch(schema):
        raise ValueError("nome de schema inválido")
    return schema


def classificar(exc: BaseException) -> str:
    """Classificação curta da falha, sem expor a mensagem original."""
    from pydantic import ValidationError
    from sqlalchemy.exc import SQLAlchemyError

    if isinstance(exc, SQLAlchemyError):
        return "banco"
    if isinstance(exc, ValidationError):
        return "payload"
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return "conexao"
    return "handler"


def motivo_falha(exc: BaseException) -> str:
    """`NomeDaExcecao (classe)`: nunca `str(exc)` (SQLAlchemy inclui SQL, parâmetros, DSN)."""
    return f"{type(exc).__name__} ({classificar(exc)})"
