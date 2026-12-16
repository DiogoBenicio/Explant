"""Fonte ANA, telemetria pública (serviço .asmx legado, sem credencial). Design D1-D5 da change add-weather-source-ana.

Catálogo (`ListaEstacoesTelemetricas`, ~4 MB, ~5,2 mil estações) e uma chamada por estação
(`DadosHidrometeorologicos`), ambas em XML de DataSet .NET lido com `defusedxml`. `DataHora` vem no horário de
Brasília (UTC-3, para todo o país) e marca o FIM do intervalo (15 min ou 1 h); chuva em mm do intervalo (o núcleo soma
na hora), nível em cm, vazão em m³/s. O adaptador só lê e converte; faixas, hora canônica e agregação são do núcleo.

A varredura é rotativa: a cada execução continua da estação onde a anterior parou (`cursor["indice"]`), dentro do
prazo do núcleo (`coletar_por_item`). Estado em `ctx.cursor`: `indice`, `vazio_desde` e `pular_ate` (por código) e
`catalogo` (reserva de 7 dias com os códigos).
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import structlog
from defusedxml import ElementTree as DefusedET
from defusedxml.common import DefusedXmlException

from .base import (Contexto, ContratoQuebrado, CorpoGrande, Definicao, ErroAutenticacao, ErroFonte, EstacaoBruta, Janela, LeituraBruta,
                   coletar_por_item)

log = structlog.get_logger("explant.weather.ana")

URL_BASE = "https://telemetriaws1.ana.gov.br/ServiceANA.asmx"
BRT = timezone(timedelta(hours=-3))      # sem horário de verão desde 2019; a ANA usa Brasília em todo o país
ANO_MIN, ANO_MAX = 2000, 2100
RESERVA_VALIDADE = timedelta(days=7)     # idade máxima do catálogo de reserva (D4)
PARADA_APOS = timedelta(days=15)         # sem dado por tanto tempo = estação parada (D3)
PULO = timedelta(hours=24)               # quanto tempo a estação parada fica sem ser consultada
MAX_CODIGOS_RESERVA = 10_000             # acima disso a reserva guarda só as ativas (cabe no 1 MB do cursor)
CODIGO_VALIDO = re.compile(r"[0-9A-Za-z]{1,16}")   # o código vem da resposta e entra na URL
TEXTO_MAX = 200
CAMPOS_DADOS = (("Chuva", "chuva_mm"), ("Nivel", "nivel_cm"), ("Vazao", "vazao_m3s"))
RAIZES_DADOS = ("DataTable", "DataSet")   # raiz das respostas de dados (a janela vazia vem como `DataTable` sem linhas)
_DECLARACAO_XML = re.compile(r"^\s*<\?xml[^>]*\?>")


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _numero(texto: str | None) -> float | None:
    """Número finito ou None (campo vazio/ausente)."""
    if texto is None:
        return None
    texto = texto.strip()
    if not texto or "_" in texto:   # float() aceita "1_000"
        return None
    try:
        n = float(texto)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def _texto(texto: str | None) -> str | None:
    texto = (texto or "").strip()
    return texto[:TEXTO_MAX] or None


def _coordenada_valida(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    return not (abs(lat) < 0.01 and abs(lon) < 0.01)   # (0,0) = "sem posição"


def _brt_para_utc(texto: str | None) -> datetime | None:
    """"YYYY-MM-DD HH:MM:SS " (com espaço no fim) em Brasília -> UTC aware; inválido = None."""
    if not texto or not texto.strip():
        return None
    try:
        local = datetime.fromisoformat(texto.strip().replace(" ", "T"))
        if not ANO_MIN <= local.year <= ANO_MAX:
            return None
        if local.tzinfo is not None:
            return local.astimezone(timezone.utc)
        return local.replace(tzinfo=BRT).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _raiz(corpo: bytes, erro: type[ErroFonte], rotulo: str):
    """XML seguro. A ANA declara UTF-8 mas às vezes responde em Latin-1: tenta UTF-8 estrito e cai para Latin-1,
    sem a declaração de encoding. Nunca propaga o conteúdo da resposta."""
    try:
        texto = corpo.decode("utf-8")
    except UnicodeDecodeError:
        texto = corpo.decode("latin-1")
    texto = _DECLARACAO_XML.sub("", texto.lstrip("﻿"), count=1)
    try:
        return DefusedET.fromstring(texto.encode("utf-8"), forbid_dtd=True, forbid_entities=True,
                                    forbid_external=True)
    except (DefusedXmlException, DefusedET.ParseError, ValueError) as e:
        raise erro(f"XML da ANA ({rotulo}) inválido ou proibido ({type(e).__name__})") from None


def _campos(elemento) -> dict[str, str]:
    """Filhos diretos por nome local (o primeiro vence)."""
    saida: dict[str, str] = {}
    for filho in elemento:
        saida.setdefault(_local(filho.tag), filho.text or "")
    return saida


def ler_catalogo(corpo: bytes) -> tuple[list[EstacaoBruta], list[str]]:
    """Estações únicas por código (o catálogo repete a mesma estação, uma linha por `Origem`) e os códigos ativos
    ordenados. Código fora de `CODIGO_VALIDO` é descartado. Sem nenhuma estação: `ContratoQuebrado`."""
    raiz = _raiz(corpo, ContratoQuebrado, "catálogo")
    por_codigo: dict[str, list[dict[str, str]]] = {}
    invalidos = 0
    for el in raiz.iter():
        if _local(el.tag) != "Table":
            continue
        c = _campos(el)
        codigo = c.get("CodEstacao", "").strip()
        if not CODIGO_VALIDO.fullmatch(codigo):
            invalidos += 1
            continue
        por_codigo.setdefault(codigo, []).append(c)
    if invalidos:
        log.warning("ana_codigo_invalido", descartadas=invalidos)
    if not por_codigo:
        raise ContratoQuebrado("catálogo da ANA sem estações")
    estacoes: list[EstacaoBruta] = []
    for codigo in sorted(por_codigo):
        linhas = por_codigo[codigo]
        c = min(linhas, key=lambda x: x.get("Origem", ""))   # a ordem das linhas oscila; a escolha, não
        lat, lon = _numero(c.get("Latitude")), _numero(c.get("Longitude"))
        ok = _coordenada_valida(lat, lon)
        mun_uf = (c.get("Municipio-UF") or "").strip()
        municipio, _, uf = mun_uf.rpartition("-")
        uf = uf.strip().upper()
        meta: dict[str, Any] = {}
        for chave, campo in (("bacia", "Bacia"), ("sub_bacia", "SubBacia"), ("rio", "NomeRio"),
                             ("operadora", "Operadora")):
            if (v := _texto(c.get(campo))) is not None:
                meta[chave] = v
        origens = sorted({o for x in linhas if (o := _texto(x.get("Origem")))})
        if origens:
            meta["origem"] = ", ".join(origens)
        if (altitude := _numero(c.get("Altitude"))) is not None:
            meta["altitude_m"] = altitude
        estacoes.append(EstacaoBruta(
            codigo=codigo,
            nome=_texto(c.get("NomeEstacao")) or codigo,
            lat=lat if ok else None,
            lon=lon if ok else None,
            tipo="hidrologica",
            municipio=_texto(municipio) if len(uf) == 2 else None,
            uf=uf if len(uf) == 2 else None,
            metadados=meta,
        ))
    ativos = sorted(c for c, linhas in por_codigo.items()
                    if any((x.get("StatusEstacao") or "").strip().lower() == "ativo" for x in linhas))
    return estacoes, ativos or sorted(por_codigo)


def ler_dados(corpo: bytes, codigo: str) -> list[LeituraBruta]:
    """Leituras de uma estação. Resposta sem dados (`ErrorTable`, janela vazia ou linhas sem nenhum valor) = lista
    vazia. Os três valores vão sempre juntos (None = ausente): a chave da leitura bruta não muda quando o nível
    chega depois da chuva, e a chuva não é somada duas vezes. XML inválido = `ErroFonte` (só desta estação)."""
    raiz = _raiz(corpo, ErroFonte, f"estação {codigo}")
    saida: list[LeituraBruta] = []
    sem_hora = 0
    linhas = 0
    for el in raiz.iter():
        if _local(el.tag) not in ("DadosHidrometereologicos", "DadosHidrometeorologicos"):
            continue
        linhas += 1
        c = _campos(el)
        if c.get("CodEstacao", "").strip() not in ("", codigo):
            continue   # linha de outra estação: nunca vai para esta
        instante = _brt_para_utc(c.get("DataHora"))
        if instante is None:
            sem_hora += 1
            continue
        valores = {chave: _numero(c.get(campo)) for campo, chave in CAMPOS_DADOS}
        if all(v is None for v in valores.values()):
            continue
        saida.append(LeituraBruta(codigo, instante, valores))
    if sem_hora:
        log.warning("ana_hora_invalida", estacao=codigo, linhas=sem_hora)
    if not linhas and not any(_local(el.tag) == "ErrorTable" for el in raiz.iter()) \
            and _local(raiz.tag) not in RAIZES_DADOS:
        raise ErroFonte(f"resposta da ANA sem o formato esperado (estação {codigo})")   # não vira "sem dados"
    return saida


def _data_hora(valor: Any) -> datetime | None:
    if not isinstance(valor, str):
        return None
    try:
        d = datetime.fromisoformat(valor)
    except ValueError:
        return None
    return d if d.tzinfo is not None else None


def _mapa(cursor: dict, chave: str, codigos: set[str]) -> dict[str, str]:
    """Mapa código -> instante ISO do cursor, sem entrada inválida nem de estação fora do catálogo."""
    bruto = cursor.get(chave)
    mapa = {c: v for c, v in bruto.items() if c in codigos and _data_hora(v) is not None} \
        if isinstance(bruto, dict) else {}
    cursor[chave] = mapa
    return mapa


class FonteAna:
    id = "ana"
    requer_credencial = False

    def __init__(self, ctx: Contexto, base: str = URL_BASE,
                 agora: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._ctx = ctx
        self._base = base.rstrip("/")
        self._agora = agora
        self._estacoes: list[EstacaoBruta] | None = None
        self._codigos: list[str] = []
        self._reserva: str | None = None   # texto da degradação quando o catálogo veio da reserva

    # ---- catálogo --------------------------------------------------------------------------------
    def _reserva_valida(self) -> tuple[list[str], datetime] | None:
        reserva = self._ctx.cursor.get("catalogo")
        if not isinstance(reserva, dict):
            return None
        em, codigos = _data_hora(reserva.get("em")), reserva.get("estacoes")
        if em is None or not isinstance(codigos, list):
            return None
        idade = self._agora() - em
        if not -timedelta(days=1) <= idade <= RESERVA_VALIDADE:
            return None
        validos = [c for c in codigos if isinstance(c, str) and CODIGO_VALIDO.fullmatch(c)]
        return (validos, em) if validos else None

    async def _carregar(self) -> None:
        """Catálogo da execução (uma requisição; `estacoes()` e `coletar()` o partilham). Falhou: reserva de até
        7 dias e `degradado`; sem reserva válida, `ErroFonte`."""
        if self._estacoes is not None:
            return
        try:
            estacoes, ativos = ler_catalogo(await self._ctx.obter(f"{self._base}/ListaEstacoesTelemetricas"
                                                                  "?statusEstacoes=0&origem=0"))
        except (CorpoGrande, ErroAutenticacao):
            raise   # resposta acima do teto ou acesso recusado não é "catálogo fora do ar": a reserva não os esconde
        except ErroFonte as exc:
            reserva = self._reserva_valida()
            if reserva is None:
                raise ErroFonte(f"catálogo da ANA indisponível e sem reserva de até 7 dias ({exc})"[:400]) from None
            self._codigos, em = sorted(set(reserva[0])), reserva[1]
            self._estacoes = []   # só os códigos: nome e posição já estão gravados, não os sobrescreva
            self._reserva = f"catálogo de reserva de {em.date().isoformat()}"
            self._ctx.degradado = self._reserva
            log.warning("ana_catalogo_reserva", em=em.isoformat(), estacoes=len(self._codigos), motivo=str(exc)[:200])
            return
        self._estacoes = estacoes
        self._codigos = [e.codigo for e in estacoes]
        guardar = self._codigos if len(self._codigos) <= MAX_CODIGOS_RESERVA else ativos
        self._ctx.cursor["catalogo"] = {"em": self._agora().isoformat(), "estacoes": guardar}

    async def estacoes(self) -> list[EstacaoBruta]:
        await self._carregar()
        return list(self._estacoes or [])

    # ---- varredura -------------------------------------------------------------------------------
    async def coletar(self, janela: Janela) -> list[LeituraBruta]:
        await self._carregar()
        codigos, total, cursor = self._codigos, len(self._codigos), self._ctx.cursor
        vivos = set(codigos)
        vazio_desde = _mapa(cursor, "vazio_desde", vivos)
        pular_ate = _mapa(cursor, "pular_ate", vivos)
        indice = cursor.get("indice")
        inicio = indice % total if isinstance(indice, int) and not isinstance(indice, bool) and total else 0
        cursor["indice"] = inicio
        data_ini = janela.inicio.astimezone(BRT).strftime("%d/%m/%Y")
        data_fim = janela.fim.astimezone(BRT).strftime("%d/%m/%Y")

        def itens():   # no máximo uma volta por execução
            for i in range(total):
                yield (inicio + i) % total

        async def estacao(pos: int) -> list[LeituraBruta]:
            try:
                leituras = await self._estacao(codigos[pos], data_ini, data_fim, vazio_desde, pular_ate)
            except Exception:   # noqa: BLE001 - concluída com erro: o cursor avança e a varredura não trava
                cursor["indice"] = (pos + 1) % total
                raise
            cursor["indice"] = (pos + 1) % total   # item cortado pelo prazo (CancelledError) não avança
            return leituras

        leituras = await coletar_por_item(itens(), estacao, self._ctx)
        if self._reserva and self._ctx.degradado != self._reserva:
            self._ctx.degradado = f"{self._reserva}; {self._ctx.degradado}" if self._ctx.degradado else self._reserva
        return leituras

    async def _estacao(self, codigo: str, data_ini: str, data_fim: str,
                       vazio_desde: dict[str, str], pular_ate: dict[str, str]) -> list[LeituraBruta]:
        agora = self._agora()
        ate = _data_hora(pular_ate.get(codigo))
        if ate is not None and ate > agora:
            return []   # estação parada: sem requisição até o fim do pulo
        url = (f"{self._base}/DadosHidrometeorologicos?codEstacao={quote(codigo)}"
               f"&dataInicio={quote(data_ini, safe='')}&dataFim={quote(data_fim, safe='')}")
        leituras = ler_dados(await self._ctx.obter(url), codigo)
        if leituras:
            vazio_desde.pop(codigo, None)
            pular_ate.pop(codigo, None)
            return leituras
        desde = _data_hora(vazio_desde.get(codigo))
        if desde is None:
            vazio_desde[codigo] = agora.isoformat(timespec="seconds")
            desde = agora
        if agora - desde >= PARADA_APOS:
            pular_ate[codigo] = (agora + PULO).isoformat(timespec="seconds")
        return []


DEFINICAO = Definicao(
    id="ana",
    nome="ANA",
    prefixo="ANA",
    cron_padrao="5 * * * *",
    construir=lambda ctx: FonteAna(ctx),
    orcamento_padrao_s=540,   # a varredura de ~5,2 mil estações rotaciona em várias execuções (cursor)
    janela_horas_padrao=24,   # >= duração do ciclo da varredura: o que um erro descartou é relido (extend-weather-core-sources D4)
)
