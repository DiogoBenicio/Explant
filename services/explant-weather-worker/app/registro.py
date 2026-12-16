"""Registro de fontes (design D1/D3, P1): lê do ambiente `<FONTE>_ENABLED`, `_CRON`, `_RATE_POR_S` e a presença
das credenciais. Fonte nova = um módulo em `app/fontes/` que exporta `DEFINICAO`; a varredura é por `pkgutil`,
sem lista central.

Nunca guarda o valor de uma credencial: só se ela está preenchida. O adaptador lê o valor sozinho, quando precisa.
"""
from __future__ import annotations

import importlib
import os
import pkgutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import ModuleType

import structlog
from apscheduler.triggers.cron import CronTrigger

import app.fontes
from app.fontes.alertario import URL_ALERTARIO  # noqa: F401 - reexportado
from app.fontes.base import MAX_BYTES_PADRAO, Contexto, Definicao, Fonte
from app.http import MAX_BYTES_LIMITE

__all__ = ["ConfigFonte", "RESERVA_GRAVACAO_S", "JANELA_HORAS_MAX", "ORCAMENTO_S_MAX", "Contexto", "Definicao", "URL_ALERTARIO", "carregar_registro", "descobrir_definicoes"]

log = structlog.get_logger("explant.weather.registro")

_FALSOS = {"false", "0", "no", "off", "nao", "não"}
RESERVA_GRAVACAO_S = 60   # parte do orçamento que a coleta não pode usar: a gravação (design P4)
JANELA_HORAS_MAX = 8760   # 1 ano: teto de `<PREFIXO>_JANELA_HORAS`
ORCAMENTO_S_MAX = 86400   # 1 dia: teto de `<PREFIXO>_ORCAMENTO_S`


@dataclass(frozen=True)
class ConfigFonte:
    id: str
    nome: str
    habilitada: bool
    cron: str
    rate_por_s: float
    requer_credencial: bool
    credencial_presente: bool
    construir: Callable[[Contexto], Fonte]          # (ctx) -> Fonte; o `env` do registro entra no ctx
    janela_horas: int | None = None                 # `<PREFIXO>_JANELA_HORAS` ou o padrão da Definicao; None usa `WEATHER_JANELA_HORAS` (P4)
    orcamento_s: int | None = None                  # `<PREFIXO>_ORCAMENTO_S` (> 60) ou o padrão da Definicao; None = sem prazo (P4)
    max_bytes: int = MAX_BYTES_PADRAO               # teto de resposta do cliente HTTP da fonte (P5)


def descobrir_definicoes(pacote: ModuleType = app.fontes) -> list[Definicao]:
    """Importa cada módulo do pacote e junta os `DEFINICAO`, ordenados por id. Módulo sem `DEFINICAO`
    (ex.: `base`) é ignorado, com log; id ou prefixo repetido, `DEFINICAO` de outro tipo ou módulo que
    falha ao importar impedem a partida."""
    definicoes: dict[str, tuple[Definicao, str]] = {}
    prefixos: dict[str, tuple[str, str]] = {}
    for info in pkgutil.iter_modules(pacote.__path__, prefix=f"{pacote.__name__}."):
        try:
            modulo = importlib.import_module(info.name)
        except Exception as exc:  # noqa: BLE001 - qualquer falha de import derruba a partida
            raise RuntimeError(f"módulo de fonte {info.name} falhou ao carregar ({type(exc).__name__})") from None
        d = getattr(modulo, "DEFINICAO", None)
        if d is None:
            log.info("modulo_sem_definicao_ignorado", modulo=info.name)
            continue
        if not isinstance(d, Definicao):
            raise TypeError(f"DEFINICAO de {info.name} deve ser uma Definicao (recebido {type(d).__name__})")
        if d.id in definicoes:
            raise ValueError(f"fonte {d.id!r} declarada em mais de um módulo: {definicoes[d.id][1]} e {info.name}")
        if d.prefixo in prefixos:
            outro_id, outro_modulo = prefixos[d.prefixo]
            raise ValueError(f"prefixo {d.prefixo!r} usado pelas fontes {outro_id!r} ({outro_modulo}) e {d.id!r} ({info.name})")
        definicoes[d.id] = (d, info.name)
        prefixos[d.prefixo] = (d.id, info.name)
    return [definicoes[i][0] for i in sorted(definicoes)]


def _habilitada(valor: str | None) -> bool:
    if valor is None or not valor.strip():
        return True
    return valor.strip().lower() not in _FALSOS


def _inteiro_opcional(env: Mapping[str, str], nome: str, minimo: int, maximo: int, regra: str) -> int | None:
    """Vazio ou ausente = não configurado (None); não numérico ou fora de [minimo, maximo] falha nomeando só a variável."""
    bruto = (env.get(nome) or "").strip()
    if not bruto:
        return None
    try:
        valor = int(bruto)
    except ValueError:
        valor = minimo - 1
    if not minimo <= valor <= maximo:
        raise ValueError(f"{nome} {regra}")
    return valor


def _validar_padrao(valor: int, nome: str, minimo: int, maximo: int) -> int:
    """Padrão declarado na `Definicao`: as mesmas regras e tetos da variável de ambiente, checados na partida."""
    if isinstance(valor, bool) or not isinstance(valor, int) or not minimo <= valor <= maximo:
        raise ValueError(f"{nome} precisa ser um inteiro entre {minimo} e {maximo}")
    return valor


def _construir(d: Definicao, env: Mapping[str, str]) -> Callable[[Contexto], Fonte]:
    """Preenche `ctx.env` no próprio contexto da execução (sem cópia): o que a fonte escreve em `ctx.cursor`
    e `ctx.degradado` precisa voltar ao executor."""
    def construir(ctx: Contexto) -> Fonte:
        ctx.env = env
        return d.construir(ctx)
    return construir


def carregar_registro(env: Mapping[str, str] | None = None, pacote: ModuleType = app.fontes) -> list[ConfigFonte]:
    """Falha na partida (ValueError) com cron, taxa, janela, orçamento ou teto inválidos: melhor que coletar
    errado em silêncio."""
    env = os.environ if env is None else env
    saida = []
    for d in descobrir_definicoes(pacote):
        cron = (env.get(f"{d.prefixo}_CRON") or d.cron_padrao).strip()
        try:
            CronTrigger.from_crontab(cron)
            rate = float(env.get(f"{d.prefixo}_RATE_POR_S") or 1)
        except ValueError as exc:
            raise ValueError(f"configuração inválida da fonte {d.id} ({type(exc).__name__})") from None
        if rate <= 0:
            raise ValueError(f"{d.prefixo}_RATE_POR_S deve ser > 0")
        janela = _inteiro_opcional(env, f"{d.prefixo}_JANELA_HORAS", 1, JANELA_HORAS_MAX,
                                  f"precisa ser um inteiro entre 1 e {JANELA_HORAS_MAX}")
        orcamento = _inteiro_opcional(env, f"{d.prefixo}_ORCAMENTO_S", RESERVA_GRAVACAO_S + 1, ORCAMENTO_S_MAX,
                                      f"precisa ser um inteiro entre {RESERVA_GRAVACAO_S + 1} (reserva da gravação: {RESERVA_GRAVACAO_S} s) e {ORCAMENTO_S_MAX}")
        if janela is None and d.janela_horas_padrao is not None:
            janela = _validar_padrao(d.janela_horas_padrao, f"janela_horas_padrao da fonte {d.id}", 1, JANELA_HORAS_MAX)
        if orcamento is None and d.orcamento_padrao_s is not None:
            orcamento = _validar_padrao(d.orcamento_padrao_s, f"orcamento_padrao_s da fonte {d.id}",
                                        RESERVA_GRAVACAO_S + 1, ORCAMENTO_S_MAX)
        if not 0 < d.max_bytes <= MAX_BYTES_LIMITE:
            raise ValueError(f"max_bytes da fonte {d.id} deve estar entre 1 e {MAX_BYTES_LIMITE}")
        saida.append(ConfigFonte(
            id=d.id,
            nome=d.nome,
            habilitada=_habilitada(env.get(f"{d.prefixo}_ENABLED")),
            cron=cron,
            rate_por_s=rate,
            requer_credencial=bool(d.credenciais),
            credencial_presente=all((env.get(c) or "").strip() for c in d.credenciais),
            construir=_construir(d, env),
            janela_horas=janela,
            orcamento_s=orcamento,
            max_bytes=d.max_bytes,
        ))
    return saida
