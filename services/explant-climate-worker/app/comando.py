"""Handler de `climate.series.build` (design D7, D8): monta a série e grava o resultado na outbox.

Falha de negócio (parâmetro inválido, clima indisponível) vira `climate.series.failed`, sem exceção e
sem retentativa do broker, para a saga sempre receber resposta. Só erro de infraestrutura (banco,
broker) levanta, e segue retentativa e DLQ do consumidor base.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional

import structlog
from pydantic import BaseModel

from explant_shared.contratos import (
    SERIE_DIAS_MAXIMO, PayloadSerieBuild, PayloadSerieFailed, PayloadSerieReady,
)
from explant_shared.envelope import Envelope
from explant_shared.outbox import gravar_na_outbox
from explant_shared.topologia import EXCHANGE_EVENTS

from . import cache, estacoes, nasa, serie
from .config import Config

PRODUCER = "explant-climate-worker"
SCHEMA = "climate"
TIPO_READY = "climate.series.ready"
TIPO_FAILED = "climate.series.failed"
INICIO_MINIMO = date(1981, 1, 1)  # a NASA POWER (MERRA-2) começa em 1981

log = structlog.get_logger("explant.climate")

ConsultaNasa = Callable[[float, float, date, date, float], Awaitable[dict[date, nasa.DiaNasa]]]


def hoje_brasilia() -> date:
    return (datetime.now(timezone.utc) - timedelta(hours=3)).date()


def parametros_validos(p: PayloadSerieBuild, hoje: date) -> Optional[str]:
    """Devolve o motivo da rejeição, ou None se o comando é válido."""
    if not (math.isfinite(p.latitude) and -90 <= p.latitude <= 90):
        return "latitude fora da faixa"
    if not (math.isfinite(p.longitude) and -180 <= p.longitude <= 180):
        return "longitude fora da faixa"
    if p.inicio > p.fim:
        return "inicio depois de fim"
    if (p.fim - p.inicio).days + 1 > SERIE_DIAS_MAXIMO:
        return f"intervalo acima de {SERIE_DIAS_MAXIMO} dias"
    if p.inicio < INICIO_MINIMO:
        return f"inicio anterior a {INICIO_MINIMO.isoformat()}"
    if p.fim >= hoje:  # só dia fechado: o dia corrente de Brasília ainda não tem as 24 horas
        return "fim não é dia fechado"
    return None


class Servico:
    def __init__(self, cfg: Config, consultar_nasa: ConsultaNasa = nasa.consultar,
                 hoje: Callable[[], date] = hoje_brasilia) -> None:
        self.cfg = cfg
        self._consultar = consultar_nasa
        self._hoje = hoje

    async def tratar(self, sessao, env: Envelope, payload: BaseModel) -> None:
        if not isinstance(payload, PayloadSerieBuild):  # a fila só liga `climate.series.build`
            log.warning("tipo_ignorado", type=env.type)
            return
        hoje = self._hoje()
        rejeicao = parametros_validos(payload, hoje)
        if rejeicao:
            log.warning("serie_parametros_invalidos", motivo=rejeicao)
            await self._responder(sessao, env, TIPO_FAILED,
                                  PayloadSerieFailed(motivo="parametros_invalidos").model_dump(mode="json"))
            return

        dias = serie.dias_do_intervalo(payload.inicio, payload.fim)
        por_estacao = await estacoes.agregar(
            sessao, payload.latitude, payload.longitude, payload.inicio, payload.fim,
            self.cfg.raio_km, self.cfg.cobertura_min_horas,
        )
        precisam = serie.dias_que_precisam_da_nasa(dias, por_estacao)
        dados_nasa: dict[date, nasa.DiaNasa] = {}
        if precisam:
            dados_nasa = await self._nasa(sessao, payload, precisam)

        # com a NASA fora, ficam ausentes só os dias que nem estação nem cache cobriram
        registros, ausentes = serie.fundir(dias, por_estacao, dados_nasa)
        if ausentes:
            log.warning("serie_clima_indisponivel", dias_ausentes=len(ausentes))
            await self._responder(
                sessao, env, TIPO_FAILED,
                PayloadSerieFailed(motivo="clima_indisponivel", datas_ausentes=ausentes).model_dump(mode="json"),
            )
            return

        pronto = PayloadSerieReady(dias=registros)
        log.info("serie_montada", dias=len(registros), dias_da_nasa=len(precisam))
        await self._responder(sessao, env, TIPO_READY, pronto.model_dump(mode="json"))

    async def _nasa(self, sessao, p: PayloadSerieBuild, precisam: list[date]) -> dict[date, nasa.DiaNasa]:
        """Cache primeiro; uma só consulta (do primeiro ao último dia que falta) se algo faltar.

        NASA indisponível não levanta: devolve só o que o cache cobriu."""
        lat, lon = nasa.arredondar(p.latitude), nasa.arredondar(p.longitude)
        dados = await cache.ler(sessao, lat, lon, min(precisam), max(precisam))
        faltam = [d for d in precisam if d not in dados]
        if not faltam:
            log.info("nasa_cache_completo", dias=len(precisam))
            return dados
        try:
            novos = await self._consultar(lat, lon, min(faltam), max(faltam), self.cfg.nasa_timeout_s)
        except nasa.NasaIndisponivel as exc:
            log.warning("nasa_indisponivel", erro=str(exc))
            return dados
        await cache.gravar(sessao, lat, lon, novos)
        log.info("nasa_consultada", dias_pedidos=len(faltam), dias_recebidos=len(novos))
        return {**dados, **novos}

    @staticmethod
    async def _responder(sessao, origem: Envelope, tipo: str, payload: dict) -> None:
        resposta = Envelope.criar(tipo, payload, PRODUCER, origem=origem)
        await gravar_na_outbox(sessao, resposta, EXCHANGE_EVENTS, tipo, schema=SCHEMA)
