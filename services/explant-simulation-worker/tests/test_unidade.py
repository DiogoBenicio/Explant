"""Unitários puros (sem Postgres, broker nem AquaCrop)."""
import os

import pytest

from explant_simulation.config import desde_ambiente
from explant_simulation.erros import ParametroInvalido
from explant_simulation.piscina import Piscina
from explant_simulation.saga import ERRO_TEXTO, motivo_da_excecao


def test_config_padroes_e_validacao():
    cfg = desde_ambiente({})
    assert (cfg.saga_timeout_s, cfg.concorrencia) == (180.0, 2)
    assert desde_ambiente({"SIMULATION_CONCORRENCIA": "4"}).concorrencia == 4
    with pytest.raises(ValueError):
        desde_ambiente({"SIMULATION_CONCORRENCIA": "0"})


def test_motivo_da_excecao():
    assert motivo_da_excecao(ParametroInvalido("x")) == "parametros_invalidos"
    assert motivo_da_excecao(ValueError("x")) == "erro_interno"
    assert motivo_da_excecao(RuntimeError("x")) == "erro_interno"
    assert motivo_da_excecao(IndexError("x")) == "erro_interno"
    assert set(ERRO_TEXTO) == {"parametros_invalidos", "clima_indisponivel", "tempo_esgotado", "erro_interno"}


def _soma(parametros, dias):
    return {"n": len(dias), "x": parametros["x"]}


def _morre(parametros, dias):
    os._exit(1)


async def test_piscina_executa_no_processo_filho():
    p = Piscina(1, funcao=_soma, contexto="fork")
    try:
        assert await p.executar({"x": 7}, [1, 2]) == {"n": 2, "x": 7}
    finally:
        p.encerrar()


async def test_piscina_quebrada_e_recriada():
    from concurrent.futures.process import BrokenProcessPool
    p = Piscina(1, funcao=_morre, contexto="fork")
    try:
        with pytest.raises(BrokenProcessPool):
            await p.executar({}, [])
        assert p._pool is None  # recriado na próxima chamada
        p._funcao = _soma
        assert await p.executar({"x": 1}, []) == {"n": 0, "x": 1}
    finally:
        p.encerrar()
