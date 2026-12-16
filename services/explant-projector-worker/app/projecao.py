"""Handler de pipeline.ping: upsert em leitura.pings tolerando fora de ordem."""
from __future__ import annotations

import json

import structlog
from sqlalchemy import text

from explant_shared.envelope import Envelope

log = structlog.get_logger()

# O registro só é sobrescrito por um occurred_at mais novo; o atraso é calculado pelo banco.
UPSERT = text(
    "INSERT INTO leitura.pings (message_id, sequencia, occurred_at, projetado_em) "
    "VALUES (:id, :seq, :occ, now()) "
    "ON CONFLICT (message_id) DO UPDATE SET sequencia = EXCLUDED.sequencia, "
    "occurred_at = EXCLUDED.occurred_at, projetado_em = EXCLUDED.projetado_em "
    "WHERE EXCLUDED.occurred_at > leitura.pings.occurred_at"
)


async def projetar_ping(sessao, env: Envelope, payload) -> None:
    await sessao.execute(UPSERT, {"id": env.message_id, "seq": payload.sequencia, "occ": env.occurred_at})
    log.info("ping_projetado", message_id=str(env.message_id), correlation_id=env.correlation_id, sequencia=payload.sequencia)


_VARIAVEIS = (
    "chuva_mm", "temperatura_c", "umidade_pct", "pressao_hpa", "vento_ms",
    "vento_dir_graus", "radiacao_mj_m2", "nivel_cm", "vazao_m3s", "qualidade", "completa",
)

UPSERT_ESTACAO = text(
    "INSERT INTO leitura.estacao (fonte, codigo, nome, lat, lon, tipo, municipio, uf, metadados, occurred_at, projetado_em) "
    "VALUES (:fonte, :codigo, :nome, :lat, :lon, :tipo, :municipio, :uf, CAST(:metadados AS jsonb), :occ, now()) "
    "ON CONFLICT (fonte, codigo) DO UPDATE SET nome = EXCLUDED.nome, lat = EXCLUDED.lat, lon = EXCLUDED.lon, "
    "tipo = EXCLUDED.tipo, municipio = EXCLUDED.municipio, uf = EXCLUDED.uf, metadados = EXCLUDED.metadados, "
    "occurred_at = EXCLUDED.occurred_at, projetado_em = EXCLUDED.projetado_em "
    "WHERE leitura.estacao.occurred_at < EXCLUDED.occurred_at"
)

UPSERT_OBSERVACAO = text(
    "INSERT INTO leitura.observacao_horaria (fonte, codigo, hora_utc, " + ", ".join(_VARIAVEIS)
    + ", occurred_at, projetado_em) VALUES (:fonte, :codigo, :hora_utc, "
    + ", ".join(f":{v}" for v in _VARIAVEIS)
    + ", :occ, now()) ON CONFLICT (fonte, codigo, hora_utc) DO UPDATE SET "
    + ", ".join(f"{v} = EXCLUDED.{v}" for v in _VARIAVEIS)
    + ", occurred_at = EXCLUDED.occurred_at, projetado_em = EXCLUDED.projetado_em "
    "WHERE leitura.observacao_horaria.occurred_at < EXCLUDED.occurred_at"
)

UPSERT_SAUDE = text(
    "INSERT INTO leitura.fonte_saude (fonte, nome, habilitada, status, ultimo_sucesso, execucao, occurred_at, atualizado_em) "
    "VALUES (:fonte, :nome, :habilitada, :status, :ultimo_sucesso, CAST(:execucao AS jsonb), :occ, now()) "
    "ON CONFLICT (fonte) DO UPDATE SET nome = EXCLUDED.nome, habilitada = EXCLUDED.habilitada, "
    "status = EXCLUDED.status, ultimo_sucesso = EXCLUDED.ultimo_sucesso, execucao = EXCLUDED.execucao, "
    "occurred_at = EXCLUDED.occurred_at, atualizado_em = EXCLUDED.atualizado_em "
    "WHERE leitura.fonte_saude.occurred_at < EXCLUDED.occurred_at"
)


async def projetar_estacao(sessao, env: Envelope, payload) -> None:
    params = payload.model_dump(mode="json", exclude={"metadados"})
    params.update(metadados=json.dumps(payload.metadados), occ=env.occurred_at)
    await sessao.execute(UPSERT_ESTACAO, params)
    log.info("estacao_projetada", message_id=str(env.message_id), correlation_id=env.correlation_id,
             fonte=payload.fonte, codigo=payload.codigo)


async def projetar_observacoes(sessao, env: Envelope, payload) -> None:
    linhas = []
    for o in payload.observacoes:
        d = o.model_dump()
        d.update(fonte=payload.fonte, occ=env.occurred_at)
        linhas.append(d)
    await sessao.execute(UPSERT_OBSERVACAO, linhas)
    log.info("observacoes_projetadas", message_id=str(env.message_id), correlation_id=env.correlation_id,
             fonte=payload.fonte, quantidade=len(linhas))


async def projetar_saude(sessao, env: Envelope, payload) -> None:
    execucao = payload.execucao.model_dump_json() if payload.execucao else None
    await sessao.execute(UPSERT_SAUDE, {
        "fonte": payload.fonte, "nome": payload.nome, "habilitada": payload.habilitada,
        "status": payload.status, "ultimo_sucesso": payload.ultimo_sucesso,
        "execucao": execucao, "occ": env.occurred_at,
    })
    log.info("saude_projetada", message_id=str(env.message_id), correlation_id=env.correlation_id,
             fonte=payload.fonte, status=payload.status)
