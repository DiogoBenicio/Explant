---
name: kb-api-contract
description: Onde o contrato HTTP da simulação vive no código, armadilhas e divergências. O contrato em si está na spec simulation-api.
---

# Contrato da API (código)

Fontes: `openspec/specs/simulation-api/spec.md` (**dona do contrato**: entrada, saída, status, CORS), `openspec/specs/crop-simulation/spec.md` (campos e unidades da saída), `proj-lambda/lambda_function.py` (`lambda_handler`), `README.md` (API Overview)

## Onde fica
- Parse do corpo, padrões e validações antecipadas (antes de buscar a NASA): `lambda_handler`; helper `_erro(status, corpo)` monta as respostas de erro.
- Resposta 200 com `json.dumps(..., ensure_ascii=False)`; `_erro` usa `json.dumps` sem `ensure_ascii=False` (acentos escapados).
- Mapeamento de exceções em status no fim do handler.
- Documentação pública: `README.md` → sempre atualizar junto (rule de tasks do `config.yaml`).
- Cliente que consome: `explant-web/app.js` `callApiWithRetries` e `onSimulate` (ver `kb-frontend-js`).

## Contrato assíncrono (gateway)
- `POST /api/simulations` → 202 `{id}` (ou 400 como na Lambda); `GET /api/simulations/{id}` (status, transições, resultado, erro) e `/{id}/events` (SSE; `Last-Event-ID` reenvia só o que falta). Corpo igual ao da Lambda; `agua` normalizada pelo gateway, que lê `regions.json`. Spec e README são donos; a Lambda segue no ar sem mudança.
- Falha traz `motivo`: `parametros_invalidos`, `clima_indisponivel` (+`datas_ausentes`), `tempo_esgotado`, `erro_interno`.

## Armadilhas
- `alt_cm` é profundidade da **raiz**, não altura da planta (o rótulo do gráfico induz ao erro).
- Os erros não têm formato único: cada 400 tem chaves diferentes (`regioes_validas`, `culturas_validas`, `formato` ou só `error`).
- Validados com 400: `daily` booleano, `dt_f` > `dt_i`, `crop` na lista, `agua` (FC/WP/SAT ou 0–100). Dados NASA com -999 → 502 com `details` listando datas (pode ser enorme).
- `details = str(e)` em 500 e 502 vaza detalhe interno: **dono deste fato** (citado em `kb-security`).
- `regiao` sem validação de tipo: `true` vira região 1, `1.9` vira 1; texto vira `ValueError` → 400 com mensagem crua do Python.
- `agua` percentual pode chegar como texto ("50"); `interpretar_agua` aceita (ver `kb-aquacrop`).
- Renomear campo: regra no `context` do `openspec/config.yaml`.
- Período sem a data de plantio da cultura → 500 (ver `kb-aquacrop`).
