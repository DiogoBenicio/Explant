"""Fonte SIBH / SP Águas (API pública sem documentação, datas em UTC). Design D1-D4 da change add-weather-source-sibh.

Catálogo: `measurements/now` por tipo de posto (2 = pluviométrico, 1 = fluviométrico). Série: `measurements`,
no máximo 10 `station_prefix_ids[]` por chamada, um lote por item de `coletar_por_item`. Como a API não é
documentada, as respostas passam por modelos pydantic estritos: campo ausente ou de tipo errado vira
`ContratoQuebrado` (a execução inteira falha, nada é gravado). Só lê e converte; faixas e agregação são do núcleo.
"""
from __future__ import annotations

import json
import math
import unicodedata
from datetime import datetime, timezone
from typing import Awaitable, Callable
from urllib.parse import urlencode

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError

from .base import (
    Contexto, ContratoQuebrado, Definicao, EstacaoBruta, Janela, LeituraBruta, coletar_por_item,
)

Obter = Callable[..., Awaitable[bytes]]

log = structlog.get_logger("explant.weather.sibh")

URL_SIBH = "https://apps.spaguas.sp.gov.br/sibh/api/v2"
TIPO_FLUVIO = "1"    # nível
TIPO_PLUVIO = "2"    # chuva
LOTE = 10            # a API recusa mais de 10 station_prefix_ids por chamada (HTTP 400)
DONOS_PADRAO = "CEMADEN,ANA,INMET"
GAP_CHUVA_MAX_MIN = 60   # leitura de chuva com passo maior que 1 h cairia inteira numa hora só
# O SIBH entrega o nível em cm (Paraíba do Sul em Lorena ~239; medição de 2026-12-16): sem conversão.
NIVEL_PARA_CM = 1.0
NIVEL_MIN_CM, NIVEL_MAX_CM = -500.0, 5000.0   # fora disso é cota absoluta (ex.: 83883), não nível


class _Modelo(BaseModel):
    # estrito: tipos não são coagidos e campo ausente é erro; campos extras da origem são ignorados
    model_config = ConfigDict(strict=True, extra="ignore")


class _Posto(_Modelo):
    station_prefix_id: str
    station_name: str
    station_type_id: str
    station_owner: str
    latitude: str | float | None
    longitude: str | float | None
    city: str | None = None
    ugrhi_name: str | None = None
    measurement_gap: int | None = None


class _Catalogo(_Modelo):
    measurements: list[_Posto]


class _Medicao(_Modelo):
    station_prefix_id: str
    station_type_id: str
    measurement_gap: int
    date: str                    # "YYYY/MM/DD HH:MM", UTC, fim do período
    value: float | None          # a chave é obrigatória; o valor pode ser nulo


class _Medicoes(_Modelo):
    measurements: list[_Medicao]


def _validar(modelo: type[BaseModel], corpo: bytes, o_que: str):
    try:
        return modelo.model_validate(json.loads(corpo))
    except (ValidationError, ValueError, RecursionError) as e:  # JSON inválido (UnicodeDecodeError é ValueError)
        # não propaga o conteúdo da resposta; só os campos que falharam
        campos = ""
        if isinstance(e, ValidationError):
            campos = ": " + ", ".join(sorted({".".join(str(p) for p in x["loc"][:3]) for x in e.errors()[:5]}))
        raise ContratoQuebrado(f"resposta do SIBH ({o_que}) fora do contrato ({type(e).__name__}){campos}") from None


def _dono(nome: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.upper().split())


def donos_ignorados(env_valor: str | None) -> frozenset[str]:
    """`SIBH_SKIP_OWNERS` (sem caixa nem acentos); variável ausente usa o padrão, vazia ignora ninguém."""
    bruto = DONOS_PADRAO if env_valor is None else env_valor
    return frozenset(d for d in (_dono(p) for p in bruto.split(",")) if d)


def _coordenada(valor: str | float | None) -> float | None:
    if valor is None:
        return None
    try:
        n = float(valor)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def _coordenada_valida(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    return not (abs(lat) < 0.01 and abs(lon) < 0.01)  # (0,0) = "sem posição"


def _data_utc(texto: str) -> datetime:
    try:
        return datetime.strptime(texto, "%Y/%m/%d %H:%M").replace(tzinfo=timezone.utc)
    except ValueError:
        raise ContratoQuebrado("data de medição do SIBH fora do formato YYYY/MM/DD HH:MM") from None


def _minuto(instante: datetime) -> str:
    return instante.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")


class FonteSibh:
    id = "sibh"
    requer_credencial = False

    def __init__(self, ctx: Contexto, url: str | None = None, donos: frozenset[str] | None = None) -> None:
        self._ctx = ctx
        self._url = (url or URL_SIBH).rstrip("/")
        self._donos = donos_ignorados(ctx.env.get("SIBH_SKIP_OWNERS")) if donos is None else donos

    async def _catalogo(self) -> list[_Posto]:
        """Postos pluviométricos e fluviométricos, sem os de dono ignorado e sem id repetido."""
        postos: dict[str, _Posto] = {}
        for tipo in (TIPO_PLUVIO, TIPO_FLUVIO):
            consulta = urlencode({"station_type_id": tipo, "hours": 24, "show_all": "true",
                                  "serializer": "complete", "public": "true"})
            corpo = await self._ctx.obter(f"{self._url}/measurements/now?{consulta}")
            lista = _validar(_Catalogo, corpo, "catálogo").measurements
            if not lista:
                raise ContratoQuebrado("catálogo do SIBH sem postos")
            for p in lista:
                if _dono(p.station_owner) in self._donos or p.station_prefix_id in postos:
                    continue
                postos[p.station_prefix_id] = p
        return list(postos.values())

    async def estacoes(self) -> list[EstacaoBruta]:
        saida = []
        for p in await self._catalogo():
            lat, lon = _coordenada(p.latitude), _coordenada(p.longitude)
            ok = _coordenada_valida(lat, lon)
            saida.append(EstacaoBruta(
                codigo=p.station_prefix_id,
                nome=p.station_name.strip(),
                lat=lat if ok else None,
                lon=lon if ok else None,
                tipo="hidrologica" if p.station_type_id == TIPO_FLUVIO else "pluviometrica",
                municipio=p.city,
                uf="SP",
                metadados={k: v for k, v in (("dono", p.station_owner), ("ugrhi", p.ugrhi_name),
                                             ("passo_min", p.measurement_gap)) if v is not None},
            ))
        return saida

    async def coletar(self, janela: Janela) -> list[LeituraBruta]:
        ids = [p.station_prefix_id for p in await self._catalogo()]
        permitidos = set(ids)
        lotes = [ids[i:i + LOTE] for i in range(0, len(ids), LOTE)]

        descartadas: list[tuple[str, float]] = []

        async def lote(codigos: list[str]) -> list[LeituraBruta]:
            consulta = urlencode([("station_prefix_ids[]", c) for c in codigos]
                                 + [("start_date", _minuto(janela.inicio)), ("end_date", _minuto(janela.fim))])
            corpo = await self._ctx.obter(f"{self._url}/measurements?{consulta}")
            saida, longas, fora = [], 0, []
            for m in _validar(_Medicoes, corpo, "medições").measurements:
                instante = _data_utc(m.date)       # valida o formato mesmo sem valor
                if m.station_prefix_id not in permitidos or m.value is None:
                    continue
                if m.station_type_id == TIPO_FLUVIO:
                    nivel = m.value * NIVEL_PARA_CM
                    if not NIVEL_MIN_CM <= nivel <= NIVEL_MAX_CM:
                        fora.append((m.station_prefix_id, nivel))
                        continue
                    valores = {"nivel_cm": nivel}
                elif m.measurement_gap > GAP_CHUVA_MAX_MIN:
                    longas += 1
                    continue
                else:
                    valores = {"chuva_mm": m.value}
                saida.append(LeituraBruta(m.station_prefix_id, instante, valores))
            if longas:
                log.warning("sibh_chuva_passo_longo", leituras=longas)
            descartadas.extend(fora)
            return saida

        try:
            return await coletar_por_item(lotes, lote, self._ctx)
        finally:
            if descartadas:   # um único log por execução: postos distintos (até 20) e a contagem
                postos = {}
                for codigo, nivel in descartadas:
                    postos.setdefault(codigo, nivel)
                log.warning("sibh_nivel_fora_da_faixa", leituras=len(descartadas), postos=len(postos),
                            amostra=dict(list(postos.items())[:20]))


DEFINICAO = Definicao(
    id="sibh",
    nome="SIBH / SP Águas",
    prefixo="SIBH",
    cron_padrao="10 * * * *",
    construir=lambda ctx: FonteSibh(ctx, ctx.env.get("SIBH_URL") or URL_SIBH),
)
