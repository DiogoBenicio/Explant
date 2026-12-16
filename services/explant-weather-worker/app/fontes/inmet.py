"""Fonte INMET: estações automáticas, dado horário em UTC (change add-weather-source-inmet, D1-D3).

Opção (b) do design: uma chamada por estação e por janela, com `coletar_por_item` e orçamento. O catálogo
(`/estacoes/T`) e o formato dos dados seguem a documentação pública da API; a tarefa 1.1 os confirma com o token
real (ver "Suposições" em `tasks.md`). Só lê e converte: faixas, sentinelas, hora e agregação são do núcleo.

O token vai no caminho da URL (exigência da API): a URL nunca entra em log nem em mensagem de erro (só host e
status, em `app.http`), e as mensagens deste módulo não a citam. O corpo da resposta também não é repetido.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from urllib.parse import quote

import structlog

from .alertario import _coordenada_valida, _numero
from .base import (
    Contexto, ContratoQuebrado, CorpoGrande, Definicao, ErroAutenticacao, ErroFonte, EstacaoBruta, Janela,
    LeituraBruta, coletar_por_item)

log = structlog.get_logger("explant.weather.inmet")

URL_BASE = "https://apitempo.inmet.gov.br"
URL_CATALOGO = f"{URL_BASE}/estacoes/T"          # T = automáticas
ANO_MIN, ANO_MAX = 2000, 2100
# Campo da API -> variável canônica. Todas as chaves saem em toda leitura (valor None se ausente): a chave de
# deduplicação do núcleo depende do conjunto de variáveis, e uma correção tardia não pode duplicar a chuva.
CAMPOS = {
    "CHUVA": "chuva_mm",
    "TEM_INS": "temperatura_c",
    "UMD_INS": "umidade_pct",
    "PRE_INS": "pressao_hpa",
    "VEN_VEL": "vento_ms",
    "VEN_DIR": "vento_dir_graus",
    "RAD_GLO": "radiacao_mj_m2",
}
AUSENTES = frozenset({9999.0, -9999.0, -999.0})  # sentinelas: precisam ser vistas ANTES da conversão de unidade
KJ_PARA_MJ = 1000.0


def _valor(bruto) -> float | None:
    """Número da API (vem como texto) ou None se nulo, vazio, não numérico ou sentinela de ausente."""
    if bruto is None or isinstance(bruto, bool):
        return None
    n = _numero(str(bruto))
    return None if n is None or n in AUSENTES else n


def _radiacao_mj(bruto) -> float | None:
    """kJ/m² -> MJ/m². Negativa (ruído noturno do sensor) vira 0."""
    kj = _valor(bruto)
    return None if kj is None else max(kj, 0.0) / KJ_PARA_MJ


def _instante(dia, hora) -> datetime | None:
    """`DT_MEDICAO` ("YYYY-MM-DD") + `HR_MEDICAO` ("1200", também "12:00" ou "12") em UTC; inválido = None."""
    try:
        d = date.fromisoformat(str(dia).strip()[:10])
        h = str(hora).strip().replace(":", "")
        hh, mm = (int(h[:-2]), int(h[-2:])) if len(h) > 2 else (int(h), 0)
        if not ANO_MIN <= d.year <= ANO_MAX:
            return None
        return datetime(d.year, d.month, d.day, hh, mm, tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _json_lista(corpo: bytes, o_que: str) -> list:
    try:
        dados = json.loads(corpo)
    except (ValueError, RecursionError):   # JSONDecodeError e UnicodeDecodeError são ValueError
        raise ContratoQuebrado(f"{o_que} do INMET não é JSON") from None
    if not isinstance(dados, list):
        raise ContratoQuebrado(f"{o_que} do INMET não é uma lista")
    return dados


class FonteInmet:
    id = "inmet"
    requer_credencial = True

    def __init__(self, ctx: Contexto) -> None:
        self._ctx = ctx
        token = (ctx.env.get("INMET_TOKEN") or "").strip()
        if not token:
            raise ValueError("INMET_TOKEN não configurado")
        self._token = quote(token, safe="")    # no caminho da URL: sem "/" nem "?" soltos
        self._catalogo: list[EstacaoBruta] | None = None

    async def estacoes(self) -> list[EstacaoBruta]:
        if self._catalogo is None:
            itens = _json_lista(await self._ctx.obter(URL_CATALOGO), "catálogo")
            vistos: dict[str, EstacaoBruta] = {}
            for e in itens:
                if not isinstance(e, dict):
                    continue
                codigo = str(e.get("CD_ESTACAO") or "").strip()
                if not codigo or codigo in vistos:
                    continue
                lat, lon = _numero(_texto(e.get("VL_LATITUDE"))), _numero(_texto(e.get("VL_LONGITUDE")))
                ok = _coordenada_valida(lat, lon)
                alt = _numero(_texto(e.get("VL_ALTITUDE")))
                vistos[codigo] = EstacaoBruta(
                    codigo=codigo,
                    nome=str(e.get("DC_NOME") or "").strip(),
                    lat=lat if ok else None,
                    lon=lon if ok else None,
                    tipo="meteorologica",
                    uf=(str(e.get("SG_ESTADO") or "").strip() or None),
                    metadados={} if alt is None else {"altitude_m": alt},
                )
            if not vistos:
                raise ContratoQuebrado("catálogo do INMET sem estações")
            self._catalogo = sorted(vistos.values(), key=lambda s: s.codigo)
        return self._catalogo

    def _ordem(self, catalogo: list[EstacaoBruta]) -> list[EstacaoBruta]:
        """Rodízio: recomeça na estação seguinte à última concluída, para que um ciclo que não cabe no
        orçamento ainda cubra todas ao longo das execuções."""
        ultima = self._ctx.cursor.get("ultima")
        codigos = [s.codigo for s in catalogo]
        i = codigos.index(ultima) + 1 if ultima in codigos else 0
        return catalogo[i:] + catalogo[:i]

    async def _estacao(self, janela: Janela, est: EstacaoBruta) -> list[LeituraBruta]:
        url = (f"{URL_BASE}/token/estacao/{janela.inicio.astimezone(timezone.utc).date().isoformat()}/"
               f"{janela.fim.astimezone(timezone.utc).date().isoformat()}/{quote(est.codigo, safe='')}/{self._token}")
        try:
            # Com cabeçalho o núcleo não guarda a resposta em cache: ~600 respostas não ficam na memória.
            corpo = await self._ctx.obter(url, headers={"Accept": "application/json"})
            leituras = self._leituras(est.codigo, _json_lista(corpo, "dados"))
        except (ErroAutenticacao, CorpoGrande):
            raise
        except ContratoQuebrado:
            # Resposta ruim de UMA estação (objeto de erro, HTML, vazio): falha do item, não da execução.
            self._ctx.cursor["ultima"] = est.codigo
            raise ErroFonte("dados do INMET de uma estação em formato inesperado") from None
        except ErroFonte:
            self._ctx.cursor["ultima"] = est.codigo   # tentada: não repete no próximo ciclo
            raise
        self._ctx.cursor["ultima"] = est.codigo
        return leituras

    @staticmethod
    def _leituras(codigo: str, registros: list) -> list[LeituraBruta]:
        saida, invalidas = [], 0
        for r in registros:
            instante = _instante(r.get("DT_MEDICAO"), r.get("HR_MEDICAO")) if isinstance(r, dict) else None
            if instante is None:
                invalidas += 1
                continue
            valores = {c: (_radiacao_mj(r.get(k)) if c == "radiacao_mj_m2" else _valor(r.get(k)))
                       for k, c in CAMPOS.items()}
            saida.append(LeituraBruta(codigo, instante, valores))
        if invalidas:
            log.warning("inmet_medicao_invalida", estacao=codigo, descartadas=invalidas)
        return saida

    async def coletar(self, janela: Janela) -> list[LeituraBruta]:
        catalogo = await self.estacoes()
        return await coletar_por_item(
            self._ordem(catalogo), lambda est: self._estacao(janela, est), self._ctx)


def _texto(valor) -> str | None:
    return None if valor is None else str(valor)


DEFINICAO = Definicao(
    id="inmet",
    nome="INMET",
    prefixo="INMET",
    cron_padrao="15 * * * *",
    construir=FonteInmet,
    credenciais=("INMET_TOKEN",),
    orcamento_padrao_s=540,
)
