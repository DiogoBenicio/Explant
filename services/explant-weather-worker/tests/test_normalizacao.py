from datetime import datetime, timedelta, timezone

import pytest

from app.fontes.base import LeituraBruta
from app.normalizacao import chave_leitura, filtrar_janela, hora_da_leitura, normalizar


def utc(h, m=0, d=1):
    return datetime(2026, 1, d, h, m, tzinfo=timezone.utc)


def L(h, m, valores, cod="E1", acc=False):
    return LeituraBruta(cod, utc(h, m), valores, acc)


def test_leituras_de_15min_somam_chuva():
    ls = [L(17, 15, {"chuva_mm": 0.5}), L(17, 30, {"chuva_mm": 0.5}),
          L(17, 45, {"chuva_mm": 0.5}), L(18, 0, {"chuva_mm": 0.5})]
    obs = normalizar(ls, utc(18, 5))
    assert len(obs) == 1 and obs[0].hora_utc == utc(17)
    assert obs[0].valores["chuva_mm"] == 2.0 and obs[0].qualidade == "ok"


@pytest.mark.parametrize("sentinela", [-999, -9999, 9999])
def test_sentinela_vira_nulo_sem_suspeita(sentinela):
    obs = normalizar([L(10, 15, {"temperatura_c": sentinela, "umidade_pct": 80})], utc(12))
    assert obs[0].valores["temperatura_c"] is None
    assert obs[0].valores["umidade_pct"] == 80
    assert obs[0].qualidade == "ok"


def test_chuva_negativa_nula_e_suspeita():
    obs = normalizar([L(10, 15, {"chuva_mm": -3, "temperatura_c": 20})], utc(12))
    assert obs[0].valores["chuva_mm"] is None
    assert obs[0].qualidade == "suspeita"


def test_so_sentinela_omite_observacao_e_so_suspeita_mantem():
    assert normalizar([L(10, 15, {"chuva_mm": -999})], utc(12)) == []
    obs = normalizar([L(10, 15, {"chuva_mm": -3})], utc(12))
    assert len(obs) == 1 and obs[0].qualidade == "suspeita"


@pytest.mark.parametrize("chave,valor", [
    ("chuva_mm", 200.1), ("temperatura_c", 50.1), ("temperatura_c", -10.1),
    ("umidade_pct", 100.1), ("pressao_hpa", 799), ("pressao_hpa", 1101), ("vento_ms", 75.1)])
def test_fora_da_faixa(chave, valor):
    obs = normalizar([L(10, 15, {chave: valor})], utc(12))
    assert obs[0].valores[chave] is None
    assert obs[0].qualidade == "suspeita"


def test_limites_da_faixa_sao_validos():
    obs = normalizar([L(10, 15, {"chuva_mm": 200, "temperatura_c": -10, "umidade_pct": 100})], utc(12))
    assert obs[0].qualidade == "ok" and obs[0].valores["chuva_mm"] == 200


def test_soma_estourando_faixa_e_suspeita():
    ls = [L(10, 15, {"chuva_mm": 150}), L(10, 30, {"chuva_mm": 150})]
    obs = normalizar(ls, utc(12))
    assert obs[0].valores["chuva_mm"] is None and obs[0].qualidade == "suspeita"


def test_hora_fechando():
    ls = [L(9, 45, {"chuva_mm": 1}), L(10, 0, {"chuva_mm": 1}), L(10, 5, {"temperatura_c": 20})]
    obs = {o.hora_utc: o for o in normalizar(ls, utc(10, 5))}
    assert obs[utc(9)].completa is True
    assert obs[utc(10)].completa is False


def test_completa_no_limite_exato():
    obs = normalizar([L(9, 30, {"chuva_mm": 1})], utc(10, 0))
    assert obs[0].completa is True


@pytest.mark.parametrize("fim,hora", [((17, 15), (17, 0)), ((17, 0), (16, 0))])
def test_hora_do_alerta_rio(fim, hora):
    assert hora_da_leitura(utc(*fim)) == utc(*hora)
    obs = normalizar([L(*fim, {"chuva_mm": 3.2}, acc=True)], utc(23))
    assert obs[0].hora_utc == utc(*hora)


def test_acumulado_movel_nao_soma_e_usa_o_mais_proximo_do_fim():
    ls = [L(17, 15, {"chuva_mm": 1.0}, acc=True), L(17, 30, {"chuva_mm": 2.0}, acc=True),
          L(17, 45, {"chuva_mm": 2.5}, acc=True)]
    obs = normalizar(ls, utc(17, 50))
    assert obs[0].valores["chuva_mm"] == 2.5 and obs[0].completa is False
    obs = normalizar(ls + [L(18, 0, {"chuva_mm": 3.0}, acc=True)], utc(18, 5))
    assert obs[0].valores["chuva_mm"] == 3.0 and obs[0].completa is True


def test_acumulado_ignora_ultima_leitura_invalida():
    ls = [L(17, 45, {"chuva_mm": 2.0}, acc=True), L(18, 0, {"chuva_mm": -999}, acc=True)]
    assert normalizar(ls, utc(18, 5))[0].valores["chuva_mm"] == 2.0


def test_media_ultima_e_direcao_vetorial():
    ls = [L(10, 15, {"temperatura_c": 20, "vento_dir_graus": 350, "nivel_cm": 5}),
          L(10, 30, {"temperatura_c": 22, "vento_dir_graus": 10, "nivel_cm": 7})]
    v = normalizar(ls, utc(12))[0].valores
    assert v["temperatura_c"] == 21 and v["nivel_cm"] == 7
    assert v["vento_dir_graus"] == pytest.approx(0, abs=1e-3) or v["vento_dir_graus"] == pytest.approx(360, abs=1e-3)
    assert v["radiacao_mj_m2"] is None


def test_estacoes_separadas_e_naive_rejeitado():
    obs = normalizar([L(10, 15, {"chuva_mm": 1}, cod="B"), L(10, 15, {"chuva_mm": 2}, cod="A")], utc(12))
    assert [o.codigo_estacao for o in obs] == ["A", "B"]
    with pytest.raises(ValueError):
        hora_da_leitura(datetime(2026, 1, 1, 10))


# ---- filtro de janela e chave de leitura (núcleo) ----------------------------------------------------------

def test_filtrar_janela_mantem_so_o_que_tem_fim_na_janela():
    agora = utc(12)
    ls = [L(5, 59, {"chuva_mm": 1}),            # 6 h e 1 min antes: fora
          L(6, 0, {"chuva_mm": 1}),             # exatamente agora - 6 h: dentro
          L(12, 0, {"chuva_mm": 1}),
          L(12, 10, {"chuva_mm": 1}),           # agora + 10 min: dentro
          L(12, 11, {"chuva_mm": 1})]           # futuro: fora
    mantidas, descartadas = filtrar_janela(ls, agora, timedelta(hours=6))
    assert [(l.instante.hour, l.instante.minute) for l in mantidas] == [(6, 0), (12, 0), (12, 10)]
    assert descartadas == 2


def test_filtrar_janela_vazia_e_naive_rejeitado():
    assert filtrar_janela([], utc(12), timedelta(hours=1)) == ([], 0)
    with pytest.raises(ValueError):
        filtrar_janela([], datetime(2026, 1, 1, 12), timedelta(hours=1))


def test_chave_de_leitura_distingue_acumulado_e_variaveis():
    a = L(10, 15, {"chuva_mm": 1}, acc=True)
    assert chave_leitura(a) == chave_leitura(L(10, 15, {"chuva_mm": 9}, acc=True))      # valor não entra
    assert chave_leitura(a) != chave_leitura(L(10, 15, {"chuva_mm": 1}, acc=False))
    assert chave_leitura(L(10, 15, {"temperatura_c": 1})) != chave_leitura(L(10, 15, {"temperatura_c": 1, "umidade_pct": 2}))
    assert chave_leitura(L(10, 15, {"umidade_pct": 2, "temperatura_c": 1})) == chave_leitura(
        L(10, 15, {"temperatura_c": 1, "umidade_pct": 2}))
