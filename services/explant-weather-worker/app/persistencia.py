"""Gravação da coleta (design D5): upsert com hash, estações novas e outbox, numa só transação."""
from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy import text

from app.fontes.base import EstacaoBruta, LeituraBruta
from app.normalizacao import (
    VARIAVEIS, ObservacaoNormalizada, chave_leitura, hora_da_leitura, normalizar)
from app.retencao import aux_horas
from explant_shared.contratos import (
    ObservacaoHoraria,
    PayloadEstacaoDescoberta,
    PayloadObservacoesColetadas,
    lote_evento,
)
from explant_shared.envelope import Envelope
from explant_shared.outbox import gravar_na_outbox

log = structlog.get_logger("explant.weather.persistencia")

PRODUCER = "explant-weather-worker"
EXCHANGE = "explant.events"
TIPO_ESTACAO = "weather.station.discovered"
TIPO_LOTE = "weather.observation.collected"

# Equivalência entre fontes (change add-weather-source-inmet, D5): estação nova a até 200 m de uma estação de
# OUTRA fonte e com o mesmo nome normalizado aponta para ela em `metadados.equivalente_a` ("<fonte>:<código>").
EQUIVALENCIA_RAIO_M = 200.0
EQUIVALENCIA_BBOX_GRAUS = 0.005     # pré-filtro (~550 m), folgado para qualquer latitude do Brasil
_PREFIXOS_NOME = frozenset({"estacao", "est", "pcd", "posto"})

ESTACOES_DA_FONTE = text(
    "SELECT codigo, metadados->>'equivalente_a' AS equivalente_a FROM clima.estacao WHERE fonte = :fonte")

CANDIDATAS_EQUIVALENCIA = text(
    "SELECT fonte, codigo, nome, lat, lon, metadados->>'equivalente_a' AS equivalente_a FROM clima.estacao "
    "WHERE fonte <> :fonte AND lat BETWEEN :lat_min AND :lat_max AND lon BETWEEN :lon_min AND :lon_max")

UPSERT_FONTE = text(
    "INSERT INTO clima.fonte (id, nome) VALUES (:id, :id) ON CONFLICT (id) DO NOTHING")

# RETURNING só devolve linha inserida ou com campo alterado (WHERE ... IS DISTINCT FROM);
# xmax = 0 distingue estação nova de metadados alterados.
UPSERT_ESTACAO = text(
    "INSERT INTO clima.estacao (fonte, codigo, nome, lat, lon, tipo, municipio, uf, metadados) "
    "VALUES (:fonte, :codigo, :nome, :lat, :lon, :tipo, :municipio, :uf, CAST(:metadados AS jsonb)) "
    "ON CONFLICT (fonte, codigo) DO UPDATE SET nome = EXCLUDED.nome, lat = EXCLUDED.lat, "
    "lon = EXCLUDED.lon, tipo = EXCLUDED.tipo, municipio = EXCLUDED.municipio, uf = EXCLUDED.uf, "
    "metadados = EXCLUDED.metadados, atualizado_em = now() "
    "WHERE (clima.estacao.nome, clima.estacao.lat, clima.estacao.lon, clima.estacao.tipo, "
    "clima.estacao.municipio, clima.estacao.uf, clima.estacao.metadados) "
    "IS DISTINCT FROM (EXCLUDED.nome, EXCLUDED.lat, EXCLUDED.lon, EXCLUDED.tipo, "
    "EXCLUDED.municipio, EXCLUDED.uf, EXCLUDED.metadados) "
    "RETURNING (xmax = 0) AS nova")

# Leituras brutas da janela (D4): dedupe por (fonte, codigo, instante, chave); a mesma chave reenviada
# com outro valor corrige a leitura (a última vence).
UPSERT_BRUTAS = text(
    "INSERT INTO clima.leitura_bruta_aux (fonte, codigo, instante, chave, valores, acumulado_60min) "
    "SELECT :fonte, r.codigo, r.instante, r.chave, r.valores, r.acumulado "
    "FROM jsonb_to_recordset(CAST(:lote AS jsonb)) "
    "AS r(codigo text, instante timestamptz, chave text, valores jsonb, acumulado boolean) "
    "ON CONFLICT (fonte, codigo, instante, chave) DO UPDATE SET "
    "valores = EXCLUDED.valores, acumulado_60min = EXCLUDED.acumulado_60min")

# Todas as leituras brutas das horas afetadas: a hora h cobre os instantes (h, h + 1 h] (floor(t - 1 s)).
LER_BRUTAS = text(
    "SELECT a.codigo, a.instante, a.valores, a.acumulado_60min FROM clima.leitura_bruta_aux a "
    "JOIN jsonb_to_recordset(CAST(:horas AS jsonb)) AS h(codigo text, hora timestamptz) "
    "ON a.codigo = h.codigo AND a.instante > h.hora AND a.instante <= h.hora + interval '1 hour' "
    "WHERE a.fonte = :fonte")

# Horas ainda provisórias cujo fim já passou: sem leitura nova da estação elas nunca fechariam.
# O limite inferior (aux_horas) é o alcance das brutas guardadas.
HORAS_PENDENTES = text(
    "SELECT codigo, hora_utc FROM clima.observacao WHERE fonte = :fonte AND NOT completa "
    "AND hora_utc + interval '1 hour' <= :agora AND hora_utc >= :minimo")

_COLUNAS = ", ".join(VARIAVEIS)
_EXCLUIDAS = ", ".join(f"{v} = EXCLUDED.{v}" for v in VARIAVEIS)
_TIPOS = ", ".join(f"{v} double precision" for v in VARIAVEIS)

UPSERT_OBSERVACOES = text(
    f"INSERT INTO clima.observacao (fonte, codigo, hora_utc, {_COLUNAS}, qualidade, completa, hash) "
    f"SELECT :fonte, r.codigo, r.hora_utc, {', '.join('r.' + v for v in VARIAVEIS)}, "
    "r.qualidade, r.completa, r.hash "
    f"FROM jsonb_to_recordset(CAST(:lote AS jsonb)) AS r(codigo text, hora_utc timestamptz, {_TIPOS}, "
    "qualidade text, completa boolean, hash text) "
    f"ON CONFLICT (fonte, codigo, hora_utc) DO UPDATE SET {_EXCLUIDAS}, "
    "qualidade = EXCLUDED.qualidade, completa = EXCLUDED.completa, hash = EXCLUDED.hash, "
    "recebido_em = now() WHERE clima.observacao.hash <> EXCLUDED.hash "
    "RETURNING codigo, hora_utc")


def normalizar_nome(nome: str) -> str:
    """Nome para comparar estações: sem acentos, minúsculo, sem pontuação e sem os prefixos
    "estação", "est", "pcd" e "posto" (só no início, repetidos ou não)."""
    sem_acento = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode()
    palavras = re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).split()
    while palavras and palavras[0] in _PREFIXOS_NOME:
        palavras.pop(0)
    return " ".join(palavras)


def distancia_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine, em metros."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371008.8 * math.asin(math.sqrt(a))


async def _equivalente(sessao, fonte: str, est: EstacaoBruta) -> tuple[str, float] | None:
    """Destino final ("<fonte>:<código>", distância em m) da estação `est`, nova em `fonte`, ou None.
    Nunca encadeia (se a candidata já aponta para outra, vale o destino dela); com várias, a mais próxima."""
    nome = normalizar_nome(est.nome)
    if not nome or est.lat is None or est.lon is None:
        return None
    candidatas = (await sessao.execute(CANDIDATAS_EQUIVALENCIA, {
        "fonte": fonte,
        "lat_min": est.lat - EQUIVALENCIA_BBOX_GRAUS, "lat_max": est.lat + EQUIVALENCIA_BBOX_GRAUS,
        "lon_min": est.lon - EQUIVALENCIA_BBOX_GRAUS, "lon_max": est.lon + EQUIVALENCIA_BBOX_GRAUS})).all()
    melhor: tuple[str, float] | None = None
    for c in candidatas:
        if normalizar_nome(c.nome) != nome:
            continue
        d = distancia_m(est.lat, est.lon, c.lat, c.lon)
        if d <= EQUIVALENCIA_RAIO_M and (melhor is None or d < melhor[1]):
            melhor = (c.equivalente_a or f"{c.fonte}:{c.codigo}", d)
    return melhor


@dataclass
class ResultadoGravacao:
    estacoes_novas: int
    gravadas: int
    publicadas: int


def hash_observacao(obs: ObservacaoNormalizada) -> str:
    """Hash das variáveis canônicas, `qualidade` e `completa` (a 2.2 já arredonda os valores)."""
    base = {
        "v": {k: obs.valores.get(k) for k in VARIAVEIS},
        "q": obs.qualidade,
        "c": bool(obs.completa),
    }
    return hashlib.sha256(json.dumps(base, sort_keys=True).encode()).hexdigest()


def _linha(obs: ObservacaoNormalizada) -> dict:
    return {
        "codigo": obs.codigo_estacao,
        "hora_utc": obs.hora_utc.isoformat(),
        **{k: obs.valores.get(k) for k in VARIAVEIS},
        "qualidade": obs.qualidade,
        "completa": bool(obs.completa),
        "hash": hash_observacao(obs),
    }


def _horaria(obs: ObservacaoNormalizada) -> ObservacaoHoraria:
    return ObservacaoHoraria(
        codigo=obs.codigo_estacao, hora_utc=obs.hora_utc, qualidade=obs.qualidade,
        completa=bool(obs.completa), **{k: obs.valores.get(k) for k in VARIAVEIS})


def _valor_json(v):
    """NaN/inf não existem em jsonb: viram texto e voltam como suspeitos em `normalizar`."""
    return str(v) if isinstance(v, float) and not math.isfinite(v) else v


def _linha_bruta(chave: str, leitura: LeituraBruta) -> dict:
    return {
        "codigo": leitura.codigo_estacao,
        "instante": leitura.instante.astimezone(timezone.utc).isoformat(),
        "chave": chave,
        "valores": {k: _valor_json(v) for k, v in leitura.valores.items()},
        "acumulado": bool(leitura.acumulado_60min),
    }


async def gravar_coleta(
    sessionmaker,
    fonte: str,
    estacoes: list[EstacaoBruta],
    leituras: list[LeituraBruta],
    agora: datetime,
    correlation_id: str | None = None,
) -> ResultadoGravacao:
    """Numa só transação: estações, leituras brutas, observação recalculada de cada hora afetada
    e de cada hora provisória já vencida (agregação sobre TODAS as brutas da hora, D6), upsert por
    hash e outbox."""
    # Mesma chave duas vezes no mesmo INSERT ... ON CONFLICT é erro: a última ocorrência vence.
    brutas = {(l.codigo_estacao, l.instante.astimezone(timezone.utc), chave_leitura(l)): l for l in leituras}
    horas_novas = {(l.codigo_estacao, hora_da_leitura(l.instante)) for l in brutas.values()}

    async with sessionmaker.begin() as sessao:
        await sessao.execute(UPSERT_FONTE, {"id": fonte})

        novas = 0
        equivalencias: list[dict] = []
        # `equivalente_a` é decidido na descoberta e fica: a estação já conhecida o mantém em cada coleta.
        conhecidas = {r.codigo: r.equivalente_a for r in (await sessao.execute(
            ESTACOES_DA_FONTE, {"fonte": fonte})).all()}
        for est in {e.codigo: e for e in estacoes}.values():
            meta = {k: v for k, v in est.metadados.items() if k != "equivalente_a"}
            if est.codigo in conhecidas:
                if conhecidas[est.codigo]:
                    meta["equivalente_a"] = conhecidas[est.codigo]
            elif (eq := await _equivalente(sessao, fonte, est)) is not None:
                meta["equivalente_a"] = eq[0]
                equivalencias.append({"fonte": fonte, "codigo": est.codigo, "equivalente_a": eq[0],
                                      "distancia_m": round(eq[1], 1)})
            est = replace(est, metadados=meta)
            linha = (await sessao.execute(UPSERT_ESTACAO, {
                "fonte": fonte, "codigo": est.codigo, "nome": est.nome, "lat": est.lat, "lon": est.lon,
                "tipo": est.tipo, "municipio": est.municipio, "uf": est.uf,
                "metadados": json.dumps(est.metadados),
            })).first()
            if linha is not None:  # nova ou com metadados alterados
                novas += bool(linha.nova)
                payload = PayloadEstacaoDescoberta(
                    fonte=fonte, codigo=est.codigo, nome=est.nome, lat=est.lat, lon=est.lon,
                    tipo=est.tipo, municipio=est.municipio, uf=est.uf, metadados=est.metadados)
                await gravar_na_outbox(
                    sessao, Envelope.criar(TIPO_ESTACAO, payload.model_dump(mode="json"), PRODUCER,
                                           correlation_id=correlation_id),
                    EXCHANGE, TIPO_ESTACAO, schema="clima")

        pendentes = {(r[0], r[1]) for r in (await sessao.execute(HORAS_PENDENTES, {
            "fonte": fonte, "agora": agora, "minimo": agora - timedelta(hours=aux_horas())})).all()}
        horas = sorted(horas_novas | pendentes)

        mudadas: list[ObservacaoNormalizada] = []
        if horas:
            meses = sorted({hora.astimezone(timezone.utc).date().replace(day=1) for _, hora in horas})
            for mes in meses:
                await sessao.execute(text("SELECT clima.criar_particao(CAST(:m AS date))"), {"m": mes})

            if brutas:
                await sessao.execute(UPSERT_BRUTAS, {
                    "fonte": fonte,
                    "lote": json.dumps([_linha_bruta(c[2], l) for c, l in brutas.items()])})
            todas = [
                LeituraBruta(r[0], r[1], r[2], bool(r[3]))
                for r in (await sessao.execute(LER_BRUTAS, {
                    "fonte": fonte,
                    "horas": json.dumps([{"codigo": c, "hora": h.isoformat()} for c, h in horas])})).all()]
            ordem = normalizar(todas, agora)
            if ordem:
                retornadas = (await sessao.execute(
                    UPSERT_OBSERVACOES,
                    {"fonte": fonte, "lote": json.dumps([_linha(o) for o in ordem])})).all()
                chaves = {(r[0], r[1]) for r in retornadas}
                mudadas = [o for o in ordem if (o.codigo_estacao, o.hora_utc) in chaves]

        tamanho = lote_evento()
        for i in range(0, len(mudadas), tamanho):
            lote = PayloadObservacoesColetadas(
                fonte=fonte, observacoes=[_horaria(o) for o in mudadas[i:i + tamanho]])
            await gravar_na_outbox(
                sessao, Envelope.criar(TIPO_LOTE, lote.model_dump(mode="json"), PRODUCER,
                                       correlation_id=correlation_id),
                EXCHANGE, TIPO_LOTE, schema="clima")

    for e in equivalencias:   # depois do commit: só o que ficou gravado
        log.info("estacao_equivalente", **e)
    return ResultadoGravacao(estacoes_novas=novas, gravadas=len(mudadas), publicadas=len(mudadas))
