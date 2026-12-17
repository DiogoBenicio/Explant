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


# Simulação (design D5): upsert por id. `transicoes` acumula sem duplicar seq; status/resultado/erro
# só mudam com seq maior e um estado final nunca regride.
_APLICA = (
    "(EXCLUDED.seq > leitura.simulacao.seq AND leitura.simulacao.status NOT IN ('concluida', 'falhou'))"
)

UPSERT_SIMULACAO = text(
    "INSERT INTO leitura.simulacao (id, status, seq, transicoes, resultado, erro, atualizado_em) "
    "VALUES (:id, :status, :seq, jsonb_build_array(CAST(:transicao AS jsonb)), "
    "CAST(:resultado AS jsonb), CAST(:erro AS jsonb), now()) "
    "ON CONFLICT (id) DO UPDATE SET "
    "transicoes = CASE WHEN leitura.simulacao.transicoes @> "
    "jsonb_build_array(jsonb_build_object('seq', EXCLUDED.seq)) "
    "THEN leitura.simulacao.transicoes ELSE leitura.simulacao.transicoes || EXCLUDED.transicoes END, "
    f"status = CASE WHEN {_APLICA} THEN EXCLUDED.status ELSE leitura.simulacao.status END, "
    f"resultado = CASE WHEN {_APLICA} THEN EXCLUDED.resultado ELSE leitura.simulacao.resultado END, "
    f"erro = CASE WHEN {_APLICA} THEN EXCLUDED.erro ELSE leitura.simulacao.erro END, "
    f"seq = CASE WHEN {_APLICA} THEN EXCLUDED.seq ELSE leitura.simulacao.seq END, "
    "atualizado_em = now()"
)


async def _projetar_simulacao(sessao, env: Envelope, payload, status: str, resultado=None, erro=None) -> None:
    transicao = {"seq": payload.seq, "status": status, "instante": env.occurred_at.isoformat()}
    await sessao.execute(UPSERT_SIMULACAO, {
        "id": payload.simulacao_id, "status": status, "seq": payload.seq,
        "transicao": json.dumps(transicao),
        "resultado": None if resultado is None else json.dumps(resultado),
        "erro": None if erro is None else json.dumps(erro),
    })
    log.info("simulacao_projetada", message_id=str(env.message_id), correlation_id=env.correlation_id,
             simulacao_id=str(payload.simulacao_id), status=status, seq=payload.seq)


async def projetar_simulacao_status(sessao, env: Envelope, payload) -> None:
    await _projetar_simulacao(sessao, env, payload, payload.status)


async def projetar_simulacao_concluida(sessao, env: Envelope, payload) -> None:
    await _projetar_simulacao(sessao, env, payload, "concluida",
                              resultado=payload.resultado.model_dump(mode="json"))


async def projetar_simulacao_falha(sessao, env: Envelope, payload) -> None:
    erro = {"motivo": payload.motivo, "error": payload.error,
            "datas_ausentes": [d.isoformat() for d in payload.datas_ausentes]}
    await _projetar_simulacao(sessao, env, payload, "falhou", erro=erro)
