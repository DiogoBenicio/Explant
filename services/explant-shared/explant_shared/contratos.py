"""Catálogo de mensagens (design D4): type -> {version -> modelo de payload}.

`pipeline.ping`, os três `weather.*` os três `climate.series.*` e os quatro `simulation.*` (v1).
"""
from __future__ import annotations

import os
from datetime import date, datetime
from typing import Any, Literal, Mapping, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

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


LOTE_MAXIMO = 500  # limite do contrato v1 (fixo: não vem do ambiente)


def lote_evento() -> int:
    """Tamanho de lote do produtor: `min(WEATHER_LOTE_EVENTO, LOTE_MAXIMO)`, no mínimo 1."""
    try:
        pedido = int(os.environ.get("WEATHER_LOTE_EVENTO", str(LOTE_MAXIMO)))
    except ValueError:
        pedido = LOTE_MAXIMO
    return max(1, min(pedido, LOTE_MAXIMO))


WEATHER_LOTE_EVENTO = lote_evento()


class PayloadEstacaoDescoberta(BaseModel):
    """weather.station.discovered v1."""
    model_config = ConfigDict(extra="forbid")
    fonte: str = Field(min_length=1)
    codigo: str = Field(min_length=1)
    nome: Optional[str] = None
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lon: Optional[float] = Field(default=None, ge=-180, le=180)
    tipo: Optional[str] = None
    municipio: Optional[str] = None
    uf: Optional[str] = None
    metadados: dict[str, Any] = Field(default_factory=dict)


class ObservacaoHoraria(BaseModel):
    """Uma hora de uma estação; `hora_utc` é o início da hora (aware, UTC)."""
    model_config = ConfigDict(extra="forbid")
    codigo: str = Field(min_length=1)
    hora_utc: datetime
    chuva_mm: Optional[float] = None
    temperatura_c: Optional[float] = None
    umidade_pct: Optional[float] = None
    pressao_hpa: Optional[float] = None
    vento_ms: Optional[float] = None
    vento_dir_graus: Optional[float] = None
    radiacao_mj_m2: Optional[float] = None
    nivel_cm: Optional[float] = None
    vazao_m3s: Optional[float] = None
    qualidade: Literal["ok", "suspeita"] = "ok"
    completa: bool = False

    @field_validator("hora_utc")
    @classmethod
    def _hora_cheia_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.utcoffset() is None:
            raise ValueError("hora_utc deve ter fuso (UTC)")
        if v.utcoffset().total_seconds() != 0:
            raise ValueError("hora_utc deve estar em UTC")
        if v.minute or v.second or v.microsecond:
            raise ValueError("hora_utc deve ser o início da hora")
        return v


class PayloadObservacoesColetadas(BaseModel):
    """weather.observation.collected v1 (lote de até LOTE_MAXIMO)."""
    model_config = ConfigDict(extra="forbid")
    fonte: str = Field(min_length=1)
    observacoes: list[ObservacaoHoraria] = Field(min_length=1, max_length=LOTE_MAXIMO)


class ExecucaoFonte(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inicio: datetime
    fim: datetime
    requisicoes: int = Field(default=0, ge=0)
    gravadas: int = Field(default=0, ge=0)
    erros: int = Field(default=0, ge=0)


class PayloadSaudeFonte(BaseModel):
    """weather.source.health v1; `execucao` é None para fonte desabilitada."""
    model_config = ConfigDict(extra="forbid")
    fonte: str = Field(min_length=1)
    nome: Optional[str] = None
    habilitada: bool
    status: Literal["ok", "degradada", "falha", "sem_credencial", "desabilitada"]
    ultimo_sucesso: Optional[datetime] = None
    execucao: Optional[ExecucaoFonte] = None


SERIE_DIAS_MAXIMO = 400  # limite do contrato v1: dias por série (intervalo do comando)


class PayloadSerieBuild(BaseModel):
    """climate.series.build v1 (comando). A faixa de coordenada e a ordem das datas são
    validadas pelo serviço, que responde `climate.series.failed` (`parametros_invalidos`)."""
    model_config = ConfigDict(extra="forbid")
    latitude: float
    longitude: float
    inicio: date
    fim: date


_ORIGEM_PADRAO = r"^(nasa_power|estacoes:[1-9][0-9]*)$"


class OrigemDia(BaseModel):
    """Origem de cada variável do dia: `estacoes:<n>` (n estações) ou `nasa_power`."""
    model_config = ConfigDict(extra="forbid")
    tmax_c: str = Field(pattern=_ORIGEM_PADRAO)
    tmin_c: str = Field(pattern=_ORIGEM_PADRAO)
    chuva_mm: str = Field(pattern=_ORIGEM_PADRAO)
    rs_mj_m2: str = Field(pattern=_ORIGEM_PADRAO)


class DiaClimatico(BaseModel):
    """Um dia civil de Brasília (UTC-3) da série; `et0_mm` por Hargreaves (spec climate-data)."""
    model_config = ConfigDict(extra="forbid")
    data: date
    tmax_c: float
    tmin_c: float
    chuva_mm: float
    rs_mj_m2: float
    et0_mm: float
    origem: OrigemDia


class PayloadSerieReady(BaseModel):
    """climate.series.ready v1: um registro por dia do intervalo, em ordem de data."""
    model_config = ConfigDict(extra="forbid")
    dias: list[DiaClimatico] = Field(min_length=1, max_length=SERIE_DIAS_MAXIMO)


class PayloadSerieFailed(BaseModel):
    """climate.series.failed v1; `datas_ausentes` só no motivo `clima_indisponivel`."""
    model_config = ConfigDict(extra="forbid")
    motivo: Literal["parametros_invalidos", "clima_indisponivel"]
    datas_ausentes: list[date] = Field(default_factory=list, max_length=SERIE_DIAS_MAXIMO)


class PayloadSimulationRun(BaseModel):
    """simulation.run v1 (comando para `simulation.commands`); `agua` já normalizada pelo gateway."""
    model_config = ConfigDict(extra="forbid")
    simulacao_id: UUID
    regiao: int
    dt_i: date
    dt_f: date
    daily: bool
    agua: str = Field(min_length=1)
    crop: str = Field(min_length=1)


class PayloadSimulationStatusChanged(BaseModel):
    """simulation.status_changed v1; `seq` é o número da transição, atribuído pela saga."""
    model_config = ConfigDict(extra="forbid")
    simulacao_id: UUID
    status: Literal["recebida", "clima_solicitado", "simulando"]
    seq: int = Field(ge=1)


class ResultadoSimulacao(BaseModel):
    """Mesmo formato do corpo 200 da Lambda: `crescimento` (registros diários) e `solo`."""
    model_config = ConfigDict(extra="forbid")
    crescimento: list[dict[str, Any]]
    solo: dict[str, Any]


class PayloadSimulationCompleted(BaseModel):
    """simulation.completed v1."""
    model_config = ConfigDict(extra="forbid")
    simulacao_id: UUID
    seq: int = Field(ge=1)
    resultado: ResultadoSimulacao


class PayloadSimulationFailed(BaseModel):
    """simulation.failed v1; `datas_ausentes` só no motivo `clima_indisponivel`."""
    model_config = ConfigDict(extra="forbid")
    simulacao_id: UUID
    seq: int = Field(ge=1)
    motivo: Literal["parametros_invalidos", "clima_indisponivel", "tempo_esgotado", "erro_interno"]
    error: str = Field(min_length=1)
    datas_ausentes: list[date] = Field(default_factory=list, max_length=SERIE_DIAS_MAXIMO)

    @model_validator(mode="after")
    def _datas_so_no_clima(self) -> "PayloadSimulationFailed":
        if self.datas_ausentes and self.motivo != "clima_indisponivel":
            raise ValueError("datas_ausentes só vale para clima_indisponivel")
        return self


CATALOGO: dict[str, dict[int, type[BaseModel]]] = {
    "pipeline.ping": {1: PayloadPipelinePing},
    "weather.station.discovered": {1: PayloadEstacaoDescoberta},
    "weather.observation.collected": {1: PayloadObservacoesColetadas},
    "weather.source.health": {1: PayloadSaudeFonte},
    "climate.series.build": {1: PayloadSerieBuild},
    "climate.series.ready": {1: PayloadSerieReady},
    "climate.series.failed": {1: PayloadSerieFailed},
    "simulation.run": {1: PayloadSimulationRun},
    "simulation.status_changed": {1: PayloadSimulationStatusChanged},
    "simulation.completed": {1: PayloadSimulationCompleted},
    "simulation.failed": {1: PayloadSimulationFailed},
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
