"""Interface de fonte (design D1 da change add-weather-ingestion-alerta-rio).

O adaptador só fala com a origem (via `app.http`) e devolve dados brutos; o núcleo
normaliza, valida faixas, agrega por hora, grava (upsert), publica e mede a saúde.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

import structlog

log = structlog.get_logger("explant.weather.fontes")

MAX_BYTES_PADRAO = 5 * 1024 * 1024   # teto de resposta por fonte (única definição; `app.http.MAX_BYTES` reexporta)
MOTIVO_ITEM_MAX = 200                # tamanho do texto da última causa no motivo de degradação/erro


@dataclass(frozen=True)
class Janela:
    """Intervalo de coleta em UTC, [inicio, fim)."""
    inicio: datetime
    fim: datetime


@dataclass(frozen=True)
class EstacaoBruta:
    codigo: str
    nome: str
    lat: float | None
    lon: float | None
    tipo: str | None = None          # ex.: pluviometrica, meteorologica, hidrologica
    municipio: str | None = None
    uf: str | None = None
    metadados: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LeituraBruta:
    """Uma leitura da origem, já em unidades canônicas e com instante em UTC (aware).

    `valores` usa só as chaves canônicas (chuva_mm, temperatura_c, umidade_pct,
    pressao_hpa, vento_ms, vento_dir_graus, radiacao_mj_m2, nivel_cm, vazao_m3s);
    o valor pode ser None (ausente) ou um sentinela ainda não filtrado.
    `acumulado_60min=True` quando a origem já entrega o acumulado móvel de 60 min
    terminando em `instante` (regra floor(t - 1 s) do D6, sem somar).
    """
    codigo_estacao: str
    instante: datetime
    valores: dict[str, float | None]
    acumulado_60min: bool = False


class ErroFonte(Exception):
    """Falha da origem que conta como execução com erro (D3)."""


class ErroAutenticacao(ErroFonte):
    """Credencial recusada pela origem (cenário "Erro de autenticação")."""


class ContratoQuebrado(ErroFonte):
    """A origem mudou o formato (XML/JSON inesperado)."""


class CorpoGrande(ErroFonte):
    """Resposta acima do teto da fonte (`app.http`). Falha a execução: não vira degradação por item."""


@runtime_checkable
class Fonte(Protocol):
    id: str                      # ex.: "alertario" (igual ao prefixo das variáveis, em minúsculas)
    requer_credencial: bool

    async def estacoes(self) -> list[EstacaoBruta]: ...

    async def coletar(self, janela: Janela) -> list[LeituraBruta]: ...


@dataclass
class Contexto:
    """O que o núcleo entrega à fonte ao construí-la (design P2), uma vez por execução.

    `obter(url) -> bytes` (GET) e `enviar` (POST, ainda não ligado) vêm do cliente HTTP da execução.
    `cursor` é uma cópia de `clima.fonte_estado.cursor`: a fonte o atualiza à medida que conclui cada
    item e o núcleo o grava ao fim da execução (com sucesso ou erro; erro ao gravar as leituras mantém
    o anterior; acima de 1 MB serializado é erro). `memoria` vive no processo, por fonte, e nunca vai ao
    banco (token temporário). `prazo` é um instante de `loop.time()` ou None. `degradado` preenchido
    numa execução sem erro publica a saúde `degradada` com o texto como motivo (sem credencial).
    O núcleo entrega o mesmo objeto à fonte e o relê ao fim: `cursor` e `degradado` voltam por ele.
    `env` e `fonte` (id) são preenchidos pelo registro/executor; `fonte` só rotula logs.
    """
    obter: Callable[..., Awaitable[bytes]]
    enviar: Callable[..., Awaitable[bytes]] | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    cursor: dict[str, Any] = field(default_factory=dict)
    memoria: dict[str, Any] = field(default_factory=dict)
    prazo: float | None = None
    degradado: str | None = None
    fonte: str = ""


@dataclass(frozen=True)
class Definicao:
    """Declaração de uma fonte, exportada como `DEFINICAO` pelo módulo da fonte em `app/fontes/`."""
    id: str
    nome: str
    prefixo: str                                   # prefixo das variáveis de ambiente
    cron_padrao: str
    construir: Callable[[Contexto], Fonte]         # (ctx) -> Fonte
    credenciais: tuple[str, ...] = ()              # nomes das variáveis de credencial
    max_bytes: int = MAX_BYTES_PADRAO              # teto de resposta (até 50 MB; ligado ao cliente em P5)
    orcamento_padrao_s: int | None = None          # orçamento quando `<PREFIXO>_ORCAMENTO_S` não está no env (61..86400)
    janela_horas_padrao: int | None = None         # janela quando `<PREFIXO>_JANELA_HORAS` não está no env (1..8760)


async def coletar_por_item(itens: Iterable[Any], fn: Callable[[Any], Awaitable[list]], ctx: Contexto) -> list:
    """Coleta item a item (design P8). Devolve a concatenação do que `fn(item)` devolveu.

    Respeita `ctx.prazo` (instante de `loop.time()`; None = sem prazo): não começa item com o prazo
    vencido e interrompe o item em andamento; o item cortado não conta como tentado nem como falha
    e o prazo, sozinho, não degrada. `ErroFonte` de um item é logado (`item_falhou`), engolido e contado;
    `ErroAutenticacao`, `ContratoQuebrado` e `CorpoGrande` propagam. Se todos os itens tentados falham,
    levanta `ErroFonte`; senão, com ao menos uma falha, `ctx.degradado = "<n> de <m> itens com falha"`.
    Os dois textos trazem a última causa (só o texto do `ErroFonte`: host e status). Nenhum tentado: lista vazia.
    """
    loop = asyncio.get_running_loop()
    resultado: list = []
    tentados = 0
    falhas = 0
    ultimo = ""
    for item in itens:
        if ctx.prazo is not None and loop.time() >= ctx.prazo:
            break
        try:
            async with asyncio.timeout_at(ctx.prazo) as limite:
                dados = await fn(item)
        except (ErroAutenticacao, ContratoQuebrado, CorpoGrande):
            raise
        except ErroFonte as exc:
            tentados += 1
            falhas += 1
            ultimo = str(exc)[:MOTIVO_ITEM_MAX]
            log.warning("item_falhou", fonte=ctx.fonte, motivo=ultimo)
            continue
        except TimeoutError:
            if limite.expired():
                break
            raise
        tentados += 1
        resultado.extend(dados)
    if falhas:
        resumo = f"{falhas} de {tentados} itens com falha (último: {ultimo})"
        if falhas == tentados:
            raise ErroFonte(resumo)
        ctx.degradado = resumo
    return resultado
