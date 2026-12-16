"""Fonte Alerta Rio (XML público, hora local UTC-3). Design D1/D6/D7.

Só lê e converte; não valida faixas nem agrega (isso é do núcleo). A chuva vem do
`h01` (acumulado móvel de 60 min terminando em `hora`); `m05` e os demais acumulados
são ignorados. O download é injetado (`obter(url) -> bytes`) para o cliente HTTP.
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

import structlog
from defusedxml import ElementTree as DefusedET
from defusedxml.common import DefusedXmlException

from .base import ContratoQuebrado, Contexto, Definicao, EstacaoBruta, Janela, LeituraBruta

Obter = Callable[[str], Awaitable[bytes]]

log = structlog.get_logger("explant.weather.alertario")

URL_ALERTARIO = "https://alertario.rio.rj.gov.br/upload/xml/Chuvas.xml"
BRT = timezone(timedelta(hours=-3))  # sem horário de verão desde 2019
ANO_MIN, ANO_MAX = 2000, 2100  # fora disso a hora é lixo, não leitura
MET = {"temperatura": "temperatura_c", "umidade": "umidade_pct", "pressao": "pressao_hpa"}


def _numero(texto: str | None) -> float | None:
    """Número finito ou None (o XML usa "None" para ausente)."""
    if texto is None:
        return None
    texto = texto.strip()
    if "_" in texto:  # float() aceita "1_000"
        return None
    try:
        n = float(texto)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def _coordenada_valida(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    return not (abs(lat) < 0.01 and abs(lon) < 0.01)  # (0,0) = "sem posição"


def _brt_para_utc(texto: str | None) -> datetime | None:
    """"YYYY-MM-DDTHH:MM:SS" (ou com espaço) em BRT -> UTC aware."""
    if not texto:
        return None
    try:
        local = datetime.fromisoformat(texto.strip().replace(" ", "T"))
        if not ANO_MIN <= local.year <= ANO_MAX:
            return None
        if local.tzinfo is not None:
            return local.astimezone(timezone.utc)
        return local.replace(tzinfo=BRT).astimezone(timezone.utc)
    except (ValueError, OverflowError):  # ano 1 / 9999 estouram na conversão de fuso
        return None


class FonteAlertaRio:
    id = "alertario"
    requer_credencial = False

    def __init__(self, obter: Obter, url: str | None = None) -> None:
        self._obter = obter
        self._url = url or os.environ.get("ALERTARIO_URL", "")
        if not self._url:
            raise ValueError("ALERTARIO_URL não configurada")

    async def _raiz(self):
        corpo = await self._obter(self._url)
        try:
            raiz = DefusedET.fromstring(corpo, forbid_dtd=True, forbid_entities=True,
                                        forbid_external=True)
        except (DefusedXmlException, DefusedET.ParseError, ValueError) as e:
            # não propaga o conteúdo da resposta
            raise ContratoQuebrado(f"XML do Alerta Rio inválido ou proibido ({type(e).__name__})") from None
        if raiz.tag != "estacoes":
            raise ContratoQuebrado(f"raiz inesperada no XML do Alerta Rio: {raiz.tag!r}")
        itens = raiz.findall("estacao")
        if not itens:
            raise ContratoQuebrado("XML do Alerta Rio sem estações")
        vistos: set[str] = set()
        unicos = []
        duplicadas = 0
        for e in itens:
            codigo = (e.get("id") or "").strip()
            if not codigo:
                raise ContratoQuebrado("estação sem id no XML do Alerta Rio")
            if codigo in vistos:
                duplicadas += 1
                continue
            vistos.add(codigo)
            unicos.append(e)
        if duplicadas:
            log.warning("alertario_id_duplicado", duplicadas=duplicadas)
        return raiz, unicos

    async def estacoes(self) -> list[EstacaoBruta]:
        saida = []
        for e in (await self._raiz())[1]:
            loc = e.find("localizacao")
            lat = _numero(loc.get("latitude")) if loc is not None else None
            lon = _numero(loc.get("longitude")) if loc is not None else None
            ok = _coordenada_valida(lat, lon)
            meta = {}
            if loc is not None and loc.get("bacia"):
                meta["bacia"] = loc.get("bacia")
            if e.get("type"):
                meta["type"] = e.get("type")
            saida.append(EstacaoBruta(
                codigo=e.get("id").strip(),
                nome=(e.get("nome") or "").strip(),
                lat=lat if ok else None,
                lon=lon if ok else None,
                tipo="meteorologica" if e.get("type") == "met" else "pluviometrica",
                municipio="Rio de Janeiro",
                uf="RJ",
                metadados=meta,
            ))
        return saida

    async def coletar(self, janela: Janela) -> list[LeituraBruta]:
        # O XML é um retrato único (últimos valores); a janela não filtra aqui.
        saida = []
        sem_hora = 0
        raiz, itens = await self._raiz()
        hora_raiz = _brt_para_utc(raiz.get("hora"))
        for e in itens:
            codigo = e.get("id").strip()
            chuvas = e.find("chuvas")
            fim_chuva = _brt_para_utc(chuvas.get("hora")) if chuvas is not None else None
            if chuvas is not None and fim_chuva is None:
                sem_hora += 1  # hora inválida isola só a chuva desta estação
            if fim_chuva is not None:
                h01 = _numero(chuvas.get("h01"))
                if h01 is not None:
                    saida.append(LeituraBruta(codigo, fim_chuva, {"chuva_mm": h01}, acumulado_60min=True))
            # sem <chuvas> (ou hora ruim) as leituras de <met> seguem, na hora da própria coleta (raiz)
            fim_met = fim_chuva or hora_raiz
            met = e.find("met")
            if met is not None and fim_met is not None:
                valores = {c: v for campo, c in MET.items()
                           if (v := _numero(met.get(campo))) is not None}
                if valores:
                    saida.append(LeituraBruta(codigo, fim_met, valores))
        if sem_hora:
            log.warning("alertario_hora_invalida", estacoes=sem_hora)
        return saida


DEFINICAO = Definicao(
    id="alertario",
    nome="Alerta Rio",
    prefixo="ALERTARIO",
    cron_padrao="*/15 * * * *",
    construir=lambda ctx: FonteAlertaRio(ctx.obter, ctx.env.get("ALERTARIO_URL") or URL_ALERTARIO),
)
