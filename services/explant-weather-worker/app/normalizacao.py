"""Normalização e agregação horária (design D6 da change add-weather-ingestion-alerta-rio).

Funções puras: recebem leituras brutas e o instante "agora" e devolvem observações
horárias por (codigo_estacao, hora_utc). Sem banco, sem broker, sem relógio interno.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.fontes.base import LeituraBruta

QUALIDADE_OK = "ok"
QUALIDADE_SUSPEITA = "suspeita"

# Códigos sentinela das origens (spec "Código sentinela da origem"). 999 fica de fora:
# é pressão plausível em hPa.
SENTINELAS = frozenset({-9999.0, -999.0, 9999.0})

# Faixas físicas da spec (inclusivas). A direção do vento (0-360) é acréscimo desta
# implementação; nível, vazão e radiação não têm faixa na spec.
FAIXAS: dict[str, tuple[float, float]] = {
    "chuva_mm": (0.0, 200.0),
    "temperatura_c": (-10.0, 50.0),
    "umidade_pct": (0.0, 100.0),
    "pressao_hpa": (800.0, 1100.0),
    "vento_ms": (0.0, 75.0),
    "vento_dir_graus": (0.0, 360.0),
}

SOMA = ("chuva_mm", "radiacao_mj_m2")
MEDIA = ("temperatura_c", "umidade_pct", "pressao_hpa", "vento_ms")
DIRECAO = "vento_dir_graus"
ULTIMA = ("nivel_cm", "vazao_m3s")
VARIAVEIS = SOMA + MEDIA + (DIRECAO,) + ULTIMA

TOLERANCIA_FUTURO = timedelta(minutes=10)  # relógio da origem adiantado; além disso o dado é descartado

CASAS = 4  # arredondamento para o hash da 2.3 não oscilar por ruído de ponto flutuante


@dataclass(frozen=True)
class ObservacaoNormalizada:
    codigo_estacao: str
    hora_utc: datetime
    valores: dict[str, float | None] = field(default_factory=dict)
    qualidade: str = QUALIDADE_OK
    completa: bool = False


def hora_da_leitura(instante: datetime) -> datetime:
    """Hora UTC (início) de uma leitura com fim `instante`: floor(t - 1 s).

    Fim 17:15 -> 17:00; fim 17:00 -> 16:00.
    """
    t = _utc(instante) - timedelta(seconds=1)
    return t.replace(minute=0, second=0, microsecond=0)


def chave_leitura(leitura: LeituraBruta) -> str:
    """Distingue leituras do mesmo (estação, instante): acumulado móvel x instantânea e as variáveis que trazem.

    É a chave de deduplicação em `clima.leitura_bruta_aux`: a mesma leitura reenviada pela origem
    (snapshot repetido) cai na mesma chave e não conta duas vezes na média/soma da hora.
    """
    return ("acum:" if leitura.acumulado_60min else "inst:") + ",".join(sorted(leitura.valores))


def filtrar_janela(
    leituras: list[LeituraBruta], agora: datetime, janela: timedelta,
) -> tuple[list[LeituraBruta], int]:
    """Descarta leituras com fim fora de [agora - janela, agora + 10 min] (D6).

    Impede que dado velho ou do futuro da origem crie partição ou reescreva hora fora da janela.
    Devolve (mantidas, descartadas).
    """
    agora = _utc(agora)
    ini, fim = agora - janela, agora + TOLERANCIA_FUTURO
    mantidas = [l for l in leituras if ini <= _utc(l.instante) <= fim]
    return mantidas, len(leituras) - len(mantidas)


def _utc(instante: datetime) -> datetime:
    if instante.tzinfo is None:
        raise ValueError("instante precisa ter fuso (UTC aware)")
    return instante.astimezone(timezone.utc)


def _limpar(chave: str, valor) -> tuple[float | None, bool]:
    """Devolve (valor válido ou None, suspeito). Sentinela/ausente é nulo sem suspeita."""
    if valor is None or isinstance(valor, bool):
        return None, False
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return None, True
    if math.isnan(v) or math.isinf(v):
        return None, True
    if v in SENTINELAS:
        return None, False
    faixa = FAIXAS.get(chave)
    if faixa and not faixa[0] <= v <= faixa[1]:
        return None, True
    return v, False


def _media_vetorial(graus: list[float]) -> float | None:
    s = sum(math.sin(math.radians(g)) for g in graus)
    c = sum(math.cos(math.radians(g)) for g in graus)
    if math.hypot(s, c) < 1e-9:
        return None
    return round(math.degrees(math.atan2(s, c)) % 360.0, CASAS) % 360.0


def _agregar_hora(leituras: list[LeituraBruta]) -> tuple[dict[str, float | None], bool]:
    leituras = sorted(leituras, key=lambda x: _utc(x.instante))
    suspeita = False
    valores: dict[str, float | None] = {}
    for chave in VARIAVEIS:
        serie: list[tuple[LeituraBruta, float]] = []
        for leitura in leituras:
            v, susp = _limpar(chave, leitura.valores.get(chave))
            suspeita |= susp
            if v is not None:
                serie.append((leitura, v))
        if not serie:
            valores[chave] = None
        elif chave in SOMA:
            acumuladas = [v for l, v in serie if l.acumulado_60min]
            # Acumulado móvel de 60 min: não soma, vale o de t mais próximo do fim da hora.
            valores[chave] = acumuladas[-1] if acumuladas else sum(v for _, v in serie)
        elif chave in MEDIA:
            valores[chave] = sum(v for _, v in serie) / len(serie)
        elif chave == DIRECAO:
            valores[chave] = _media_vetorial([v for _, v in serie])
        else:
            valores[chave] = serie[-1][1]
    # A soma pode estourar a faixa mesmo com leituras válidas.
    for chave in SOMA:
        v = valores[chave]
        faixa = FAIXAS.get(chave)
        if v is not None and faixa and not faixa[0] <= v <= faixa[1]:
            valores[chave] = None
            suspeita = True
    return {k: (None if v is None else round(v, CASAS)) for k, v in valores.items()}, suspeita


def normalizar(leituras: list[LeituraBruta], agora: datetime) -> list[ObservacaoNormalizada]:
    """Agrupa por (estação, hora UTC) e devolve as observações ordenadas.

    `completa` = fim da hora <= agora. Observação sem nenhum valor e sem suspeita é
    omitida; com suspeita é mantida (valores nulos, `qualidade: "suspeita"`).
    """
    agora = _utc(agora)
    grupos: dict[tuple[str, datetime], list[LeituraBruta]] = defaultdict(list)
    for leitura in leituras:
        grupos[(leitura.codigo_estacao, hora_da_leitura(leitura.instante))].append(leitura)

    saida: list[ObservacaoNormalizada] = []
    for (codigo, hora), grupo in sorted(grupos.items()):
        valores, suspeita = _agregar_hora(grupo)
        if not suspeita and all(v is None for v in valores.values()):
            continue
        saida.append(ObservacaoNormalizada(
            codigo_estacao=codigo,
            hora_utc=hora,
            valores=valores,
            qualidade=QUALIDADE_SUSPEITA if suspeita else QUALIDADE_OK,
            completa=hora + timedelta(hours=1) <= agora,
        ))
    return saida
