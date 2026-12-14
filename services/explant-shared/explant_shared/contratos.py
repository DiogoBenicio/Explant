"""Catálogo de mensagens (design D4): type -> {version -> modelo de payload}.

Só `pipeline.ping` existe aqui. Os demais tipos do D4 (weather.*, climate.*,
simulation.*) entram nas changes que os produzem.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from pydantic import BaseModel, ConfigDict, ValidationError

from .envelope import Envelope


class ErroContrato(Exception):
    """Base: mensagem que não deve ser retentada; vai direto para a fila morta."""

    motivo = "contrato"


class MensagemMalformada(ErroContrato):
    motivo = "malformada"


class TipoDesconhecido(ErroContrato):
    motivo = "tipo_desconhecido"


class VersaoNaoSuportada(ErroContrato):
    motivo = "versao_nao_suportada"


class PayloadInvalido(ErroContrato):
    motivo = "payload_invalido"


class PayloadPipelinePing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sequencia: int = 0


CATALOGO: dict[str, dict[int, type[BaseModel]]] = {
    "pipeline.ping": {1: PayloadPipelinePing},
}


def validar(dados: "str | bytes | Mapping[str, Any]") -> tuple[Envelope, BaseModel]:
    """Valida envelope e payload; devolve (envelope, payload tipado).

    Levanta MensagemMalformada, TipoDesconhecido, VersaoNaoSuportada ou
    PayloadInvalido (todas ErroContrato) para o consumidor mandar à fila morta.
    """
    try:
        if isinstance(dados, (str, bytes, bytearray)):
            env = Envelope.model_validate_json(dados)
        else:
            env = Envelope.model_validate(dados)
    except ValidationError as e:
        raise MensagemMalformada(str(e)) from e
    versoes: Optional[dict[int, type[BaseModel]]] = CATALOGO.get(env.type)
    if versoes is None:
        raise TipoDesconhecido(env.type)
    modelo = versoes.get(env.version)
    if modelo is None:
        raise VersaoNaoSuportada(f"{env.type} v{env.version}")
    try:
        return env, modelo.model_validate(env.payload)
    except ValidationError as e:
        raise PayloadInvalido(str(e)) from e
