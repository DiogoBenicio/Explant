"""Fonte FUNCEME (API RPC pública, sem documentação). Design D1-D6 da change add-weather-source-funceme.

Descoberta: 4 instituições x 4 sensores (`v3/dado-sensor`, 16 chamadas por execução, dentro do orçamento);
o último catálogo bem-sucedido fica em `ctx.cursor["catalogo"]` (reserva de 7 dias). Série: uma chamada por
estação (`v1/dado-sensor-grafico`, os 4 sensores juntos, `periodo` = a janela de coleta em horas), uma estação por item de
`coletar_por_item`, sob `ctx.prazo`; `ctx.cursor["indice"]` avança por estação concluída, mesmo com erro.

Os rótulos de tempo da origem são UTC e marcam o FIM do intervalo (a leitura de 16:00 vai para a hora 15:00,
regra `floor(t - 1 s)` do núcleo). Chuva e demais variáveis saem como leituras instantâneas, uma por
(estação, instante, variável): o núcleo soma a chuva e tira a média do resto em cada hora. O adaptador só lê e
converte; faixas, hora canônica e janela são do núcleo.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .base import (Contexto, ContratoQuebrado, CorpoGrande, Definicao, ErroAutenticacao, ErroFonte,
                   EstacaoBruta, Janela, LeituraBruta, coletar_por_item)

log = structlog.get_logger("explant.weather.funceme")

API = "https://api1.funceme.br/rpc"
INSTITUICOES = {"INMET": 41, "CIIAGRO": 190, "INEMA-BA": 116, "FUNCEME": 1}   # nome -> id da API
SENSORES = {2: "temperatura_c", 6: "umidade_pct", 14: "pressao_hpa", 22: "chuva_mm"}
RESERVA_MAX = timedelta(days=7)
MAX_CODIGOS_RESERVA = 10_000    # acima disso a reserva guarda só os primeiros (por código): cabe no 1 MB do cursor
CODIGO_RESERVA = r"^[0-9]{1,18}$"   # código numérico ASCII: vem do cursor e entra na URL
VAR_SKIP = "FUNCEME_SKIP_INSTITUICOES"
_FORMATO_TEMPO = "%Y-%m-%d %H:%M:%S"
_PROPAGAM = (ContratoQuebrado, ErroAutenticacao, CorpoGrande)   # não viram degradação nem reserva


# ---- Contratos da origem (estritos: o que falta ou tem outro tipo é `ContratoQuebrado`) ---------------------

class _Modelo(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)


class _Geom(_Modelo):
    coordinates: list[float]


class _EstacaoDescoberta(_Modelo):
    codigo: int
    nome: str
    codigo_origem: str | None = None
    geom: _Geom | None = None
    municipio: str | None = None
    uf: str | None = None


class _ListaDescoberta(_Modelo):
    list: list[_EstacaoDescoberta]


class _Descoberta(_Modelo):
    data: _ListaDescoberta


class _Ponto(_Modelo):
    name: str
    value: str | int | float | None     # a chave é obrigatória; o valor pode vir nulo


class _SerieSensor(_Modelo):
    name: int | str
    series: list[_Ponto]


class _ListaSeries(_Modelo):
    list: list[_SerieSensor]


class _Series(_Modelo):
    data: _ListaSeries


@dataclass(frozen=True)
class _Estacao:
    codigo: str
    nome: str
    lat: float | None
    lon: float | None
    municipio: str | None
    uf: str | None
    instituicao: str
    codigo_origem: str | None


class _EstacaoReserva(_Modelo):
    """O mínimo para varrer: com a reserva `estacoes()` é vazio e nome/posição já gravados não são sobrescritos.
    Reservas antigas, com mais campos, continuam válidas (`extra="ignore"`)."""
    codigo: str = Field(pattern=CODIGO_RESERVA)
    instituicao: str


class _Reserva(_Modelo):
    em: str
    estacoes: list[_EstacaoReserva]


def _json(corpo: bytes, o_que: str) -> Any:
    try:
        return json.loads(corpo)
    except (ValueError, RecursionError):
        raise ContratoQuebrado(f"{o_que}: JSON inválido") from None


def _validar(modelo: type[BaseModel], dados: Any, o_que: str):
    """Só os caminhos dos campos com erro entram na mensagem: nunca o conteúdo da resposta."""
    try:
        return modelo.model_validate(dados)
    except ValidationError as exc:
        locais = sorted({".".join(str(p) if not isinstance(p, int) else "[]" for p in e["loc"]) for e in exc.errors()})
        raise ContratoQuebrado(f"{o_que}: fora do formato esperado (campos: {', '.join(locais[:3])})") from None


# ---- Conversões ---------------------------------------------------------------------------------------------

def _numero(valor: Any) -> float | None:
    """Número finito ou None (vazio, nulo ou ilegível = ausente; o núcleo trata sentinelas e faixas)."""
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, str):
        valor = valor.strip()
        if not valor or "_" in valor:      # float() aceita "1_000"
            return None
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _coordenadas(geom: _Geom | None) -> tuple[float | None, float | None]:
    """GeoJSON [lon, lat, ...]; fora do intervalo ou (0, 0) = sem posição."""
    if geom is None or len(geom.coordinates) < 2:
        return None, None
    lon, lat = geom.coordinates[0], geom.coordinates[1]
    if not (math.isfinite(lat) and math.isfinite(lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, None
    if abs(lat) < 0.01 and abs(lon) < 0.01:
        return None, None
    return lat, lon


def _instante(texto: str, o_que: str) -> datetime:
    """"YYYY-MM-DD HH:MM:SS" em UTC (confirmado contra a API: o rótulo mais recente acompanha a hora UTC)."""
    try:
        return datetime.strptime(texto.strip().replace("T", " ")[:19], _FORMATO_TEMPO).replace(tzinfo=timezone.utc)
    except ValueError:
        raise ContratoQuebrado(f"{o_que}: rótulo de tempo fora do formato esperado") from None


def _sensor(nome: int | str) -> int | None:
    if isinstance(nome, int):
        return nome
    texto = nome.strip()
    return int(texto) if texto.isascii() and texto.isdigit() else None


def _ignoradas(texto: str | None) -> frozenset[str]:
    """`FUNCEME_SKIP_INSTITUICOES`: nomes separados por vírgula, sem diferenciar caixa."""
    saida = set()
    for parte in (texto or "").split(","):
        nome = parte.strip().upper()
        if not nome:
            continue
        if nome not in INSTITUICOES:
            raise ErroFonte(f"{VAR_SKIP}: instituição desconhecida {parte.strip()!r} (válidas: {', '.join(sorted(INSTITUICOES))})")
        saida.add(nome)
    if saida == set(INSTITUICOES):
        raise ErroFonte(f"{VAR_SKIP} ignora todas as instituições")
    return frozenset(saida)


def periodo_da_serie(janela: Janela) -> str:
    """`periodo` de `v1/dado-sensor-grafico`: a janela de coleta em horas, arredondada para cima ("6h", "24h")."""
    horas = math.ceil((janela.fim - janela.inicio).total_seconds() / 3600)
    return f"{max(horas, 1)}h"


def _indice(bruto: Any, total: int) -> int:
    """Cursor corrompido (texto, float, negativo) recomeça de forma segura; o catálogo pode ter mudado de tamanho."""
    if isinstance(bruto, bool) or not isinstance(bruto, int):
        return 0
    return bruto % total


def leituras_da_serie(codigo: str, corpo: bytes) -> list[LeituraBruta]:
    """Série de `v1/dado-sensor-grafico` de uma estação -> leituras (uma por instante e variável, sem repetição)."""
    o_que = f"série da estação {codigo}"
    dados = _validar(_Series, _json(corpo, o_que), o_que)
    pontos: dict[tuple[datetime, str], float] = {}
    for serie in dados.data.list:
        variavel = SENSORES.get(_sensor(serie.name))
        if variavel is None:
            continue
        for ponto in serie.series:
            instante = _instante(ponto.name, o_que)
            valor = _numero(ponto.value)
            if valor is not None:
                pontos[(instante, variavel)] = valor    # ponto repetido: vale o último
    return [LeituraBruta(codigo, instante, {variavel: valor})
            for (instante, variavel), valor in sorted(pontos.items(), key=lambda kv: (kv[0][0], kv[0][1]))]


def estacoes_da_descoberta(corpo: bytes, instituicao: str) -> list[_Estacao]:
    o_que = f"descoberta da instituição {instituicao}"
    dados = _validar(_Descoberta, _json(corpo, o_que), o_que)
    saida = []
    for e in dados.data.list:
        lat, lon = _coordenadas(e.geom)
        saida.append(_Estacao(str(e.codigo), e.nome.strip() or str(e.codigo), lat, lon,
                              e.municipio, e.uf, instituicao, e.codigo_origem))
    return saida


# ---- Fonte --------------------------------------------------------------------------------------------------

class FonteFunceme:
    id = "funceme"
    requer_credencial = False

    def __init__(self, ctx: Contexto, base: str = API,
                 agora: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._ctx = ctx
        self._base = base.rstrip("/")
        self._agora = agora
        self._ignoradas = _ignoradas(ctx.env.get(VAR_SKIP))
        self._catalogo_memo: list[_Estacao] | None = None
        self._da_reserva = False    # catálogo veio da reserva: só códigos, `estacoes()` vazio

    # -- descoberta e reserva
    def _url_descoberta(self, instituicao: int, sensor: int) -> str:
        operador = "SUM" if sensor == 22 else "AVG"       # chuva soma, o resto é média do intervalo
        return (f"{self._base}/v3/dado-sensor?sensor={sensor}&instituicao={instituicao}"
                f"&intervalo=1h&periodo=24h&operador={operador}")

    async def _descobrir(self) -> list[_Estacao]:
        achadas: dict[str, _Estacao] = {}
        try:
            async with asyncio.timeout_at(self._ctx.prazo) as limite:
                for nome, id_inst in INSTITUICOES.items():
                    if nome in self._ignoradas:
                        continue
                    for sensor in SENSORES:
                        corpo = await self._ctx.obter(self._url_descoberta(id_inst, sensor))
                        for e in estacoes_da_descoberta(corpo, nome):
                            achadas.setdefault(e.codigo, e)    # estação repetida: vale a primeira
        except TimeoutError:
            if not limite.expired():
                raise
            raise ErroFonte("descoberta interrompida: orçamento esgotado") from None
        if not achadas:
            raise ErroFonte("descoberta sem estações")
        return list(achadas.values())

    def _reserva(self) -> tuple[list[_Estacao], int] | None:
        """Catálogo guardado há no máximo 7 dias (com as instituições ignoradas já fora) e a idade em dias."""
        bruto = self._ctx.cursor.get("catalogo")
        if bruto is None:
            return None
        try:
            r = _Reserva.model_validate(bruto)
            idade = self._agora() - datetime.fromisoformat(r.em)
        except (ValidationError, ValueError, TypeError):
            log.warning("funceme_reserva_invalida")
            return None
        if not timedelta(0) <= idade <= RESERVA_MAX:
            return None
        estacoes = [_Estacao(e.codigo, "", None, None, None, None, e.instituicao, None) for e in r.estacoes
                    if e.instituicao in INSTITUICOES and e.instituicao not in self._ignoradas]
        return (estacoes, idade.days) if estacoes else None

    async def _catalogo(self) -> list[_Estacao]:
        """Descoberta uma vez por execução (`estacoes()` e `coletar()` partilham o resultado)."""
        if self._catalogo_memo is not None:
            return self._catalogo_memo
        try:
            estacoes = await self._descobrir()
        except _PROPAGAM:
            raise
        except ErroFonte as exc:
            motivo = str(exc)[:150]
            reserva = self._reserva()
            if reserva is None:
                raise ErroFonte(f"descoberta indisponível e sem catálogo de reserva válido ({motivo})") from None
            estacoes, dias = reserva
            self._da_reserva = True
            self._ctx.degradado = f"descoberta indisponível ({motivo}); catálogo de reserva de {dias} dia(s)"
            log.warning("funceme_catalogo_de_reserva", dias=dias, estacoes=len(estacoes), motivo=motivo)
        else:
            guardar = [e for e in sorted(estacoes, key=lambda e: int(e.codigo))
                       if re.fullmatch(CODIGO_RESERVA, e.codigo)]
            if len(guardar) > MAX_CODIGOS_RESERVA:
                log.warning("funceme_reserva_truncada", estacoes=len(guardar), guardadas=MAX_CODIGOS_RESERVA)
                guardar = guardar[:MAX_CODIGOS_RESERVA]
            self._ctx.cursor["catalogo"] = {"em": self._agora().isoformat(), "estacoes": [
                {"codigo": e.codigo, "instituicao": e.instituicao} for e in guardar]}
        self._catalogo_memo = estacoes
        return estacoes

    # -- Fonte
    async def estacoes(self) -> list[EstacaoBruta]:
        catalogo = await self._catalogo()
        if self._da_reserva:
            return []    # só códigos: nome e posição já estão gravados, não os sobrescreva
        return [EstacaoBruta(
            codigo=e.codigo, nome=e.nome, lat=e.lat, lon=e.lon, tipo="meteorologica",
            municipio=e.municipio, uf=e.uf,
            metadados={"instituicao": e.instituicao, **({"codigo_origem": e.codigo_origem} if e.codigo_origem else {})},
        ) for e in catalogo]

    async def coletar(self, janela: Janela) -> list[LeituraBruta]:
        """Varre as estações a partir de `cursor["indice"]` até o prazo; a janela é filtrada pelo núcleo."""
        ctx = self._ctx
        periodo = periodo_da_serie(janela)
        catalogo = sorted(await self._catalogo(), key=lambda e: int(e.codigo))
        total = len(catalogo)
        inicio = _indice(ctx.cursor.get("indice"), total)
        ordem = catalogo[inicio:] + catalogo[:inicio]    # cada estação no máximo uma vez por execução
        concluidas = 0

        def avancar() -> None:
            nonlocal concluidas
            concluidas += 1
            ctx.cursor["indice"] = (inicio + concluidas) % total

        async def visitar(estacao: _Estacao) -> list[LeituraBruta]:
            url = (f"{self._base}/v1/dado-sensor-grafico?estacao={estacao.codigo}"
                   f"&sensor={','.join(str(s) for s in SENSORES)}&periodo={periodo}")
            try:
                leituras = leituras_da_serie(estacao.codigo, await ctx.obter(url))
            except ErroFonte as exc:
                if not isinstance(exc, _PROPAGAM):
                    avancar()     # erro da origem pula a estação; contrato quebrado e autenticação não
                raise
            avancar()
            return leituras

        da_descoberta = ctx.degradado
        leituras = await coletar_por_item(ordem, visitar, ctx)
        if da_descoberta and ctx.degradado != da_descoberta:
            ctx.degradado = f"{da_descoberta}; {ctx.degradado}"
        log.info("funceme_varredura", visitadas=concluidas, total=total, indice_inicial=inicio,
                 proximo_indice=ctx.cursor.get("indice", inicio), leituras=len(leituras))
        return leituras


DEFINICAO = Definicao(
    id="funceme",
    nome="FUNCEME",
    prefixo="FUNCEME",
    cron_padrao="20 * * * *",
    construir=lambda ctx: FonteFunceme(ctx),
    orcamento_padrao_s=540,   # coleta até 480 s + 60 s de gravação; `FUNCEME_ORCAMENTO_S` sobrescreve
)
