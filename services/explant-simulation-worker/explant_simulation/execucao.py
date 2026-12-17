"""Função que roda no processo filho do pool (design D3): importa o modelo só aqui, fora do loop assíncrono."""
from __future__ import annotations

import json
from typing import Any


def _json_puro(valor: Any) -> Any:
    """Converte tipos numpy para Python puro (o resultado volta ao loop e vai para o JSON da saga)."""
    return json.loads(json.dumps(valor, default=lambda o: o.item() if hasattr(o, "item") else str(o)))


def executar_modelo(parametros: dict, dias: list[dict]) -> dict:
    """`parametros`: regiao, dt_i, dt_f, daily, agua, crop. Devolve `{"crescimento": [...], "solo": {...}}`."""
    from . import modelo  # AquaCrop pesa: só no processo filho

    crescimento, solo = modelo.simular_crescimento(
        parametros["regiao"], parametros["dt_i"], parametros["dt_f"], dias,
        daily=parametros["daily"], agua=parametros["agua"], crop=parametros["crop"],
    )
    return _json_puro({"crescimento": crescimento, "solo": solo})
