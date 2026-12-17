"""Catálogo de regiões (regions.json ao lado deste módulo, copiado de proj-lambda/ na imagem). Sem AquaCrop."""
import json
import os


def carregar_regioes():
    caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), "regions.json")
    with open(caminho, encoding="utf-8") as f:
        registros = json.load(f)
    return {
        r["id"]: {"nome": r["nome"], "lat": r["lat"], "lon": r["lon"], "solo": r["solo"]}
        for r in registros
    }


REGIOES = carregar_regioes()
