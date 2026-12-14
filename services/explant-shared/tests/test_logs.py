"""Logs JSON: campos obrigatórios e filtro por correlation_id (cenário "Seguir um pedido")."""
import json

import structlog

from explant_shared import Envelope
from explant_shared.logs import configurar_logs, contexto_mensagem


def _linhas(saida: str) -> list[dict]:
    return [json.loads(l) for l in saida.splitlines() if l.strip()]


def _log_de(capsys):
    structlog.reset_defaults()
    configurar_logs("teste", nivel="INFO")
    return structlog.get_logger()


def test_campos_obrigatorios_em_json(capsys):
    log = _log_de(capsys)
    log.info("evento_simples")
    (linha,) = _linhas(capsys.readouterr().out)
    assert linha["nivel"] == "info"
    assert linha["servico"] == "teste"
    assert linha["evento"] == "evento_simples"
    assert linha["timestamp"].endswith("+00:00")


def test_contexto_mensagem_vincula_message_id_type_e_correlation(capsys):
    log = _log_de(capsys)
    env = Envelope.criar(type="pipeline.ping", payload={}, producer="teste")
    with contexto_mensagem(env):
        log.info("publicado")
    log.info("fora_do_contexto")
    publicado, fora = _linhas(capsys.readouterr().out)
    assert publicado["message_id"] == str(env.message_id)
    assert publicado["type"] == "pipeline.ping"
    assert publicado["correlation_id"] == env.correlation_id
    assert "message_id" not in fora


def test_filtro_por_correlation_id_segue_o_fluxo(capsys):
    log = _log_de(capsys)
    origem = Envelope.criar(type="pipeline.ping", payload={}, producer="api")
    derivada = Envelope.criar(type="pipeline.pong", payload={}, producer="worker", origem=origem)
    outra = Envelope.criar(type="pipeline.ping", payload={}, producer="api")

    with contexto_mensagem(origem):
        log.info("publicacao", fluxo="a")
    with contexto_mensagem(derivada):
        log.info("consumo", fluxo="a")
    with contexto_mensagem(outra):
        log.info("publicacao", fluxo="b")

    linhas = _linhas(capsys.readouterr().out)
    do_fluxo = [l for l in linhas if l["correlation_id"] == origem.correlation_id]
    assert [l["evento"] for l in do_fluxo] == ["publicacao", "consumo"]
    assert {l["type"] for l in do_fluxo} == {"pipeline.ping", "pipeline.pong"}
    assert len(linhas) == 3


def test_nivel_filtra_debug_por_padrao(capsys):
    log = _log_de(capsys)
    log.debug("oculto")
    log.warning("visivel")
    (linha,) = _linhas(capsys.readouterr().out)
    assert linha["evento"] == "visivel"
    assert linha["nivel"] == "warning"
