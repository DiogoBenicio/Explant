"""Envelope versionado de toda mensagem (spec messaging-backbone)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


def _agora() -> datetime:
    return datetime.now(timezone.utc)


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: uuid.UUID
    type: str = Field(min_length=1)
    version: int = Field(ge=1)
    occurred_at: AwareDatetime
    producer: str = Field(min_length=1)
    correlation_id: str = Field(min_length=1)
    causation_id: Optional[str] = None
    payload: dict[str, Any]

    @classmethod
    def criar(
        cls,
        type: str,
        payload: dict[str, Any],
        producer: str,
        version: int = 1,
        origem: "Optional[Envelope]" = None,
        correlation_id: Optional[str] = None,
    ) -> "Envelope":
        """Cria uma mensagem nova com message_id e occurred_at gerados.

        Com `origem`, herda o correlation_id dela e usa o message_id dela como
        causation_id. Sem `origem`, abre uma correlação nova (ou usa a informada).
        """
        mid = uuid.uuid4()
        if origem is not None:
            correlacao = origem.correlation_id
            causa = str(origem.message_id)
        else:
            correlacao = correlation_id or str(mid)
            causa = None
        return cls(
            message_id=mid,
            type=type,
            version=version,
            occurred_at=_agora(),
            producer=producer,
            correlation_id=correlacao,
            causation_id=causa,
            payload=payload,
        )

    def para_json(self) -> str:
        return self.model_dump_json()

    @classmethod
    def de_json(cls, dados: "str | bytes") -> "Envelope":
        return cls.model_validate_json(dados)
