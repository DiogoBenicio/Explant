# Design

## Context

Ver proposal.md — Why. A referência é `SibhAdapter.js` da stratolit:
- base `https://apps.spaguas.sp.gov.br/sibh/api/v2`;
- rota `measurements/now` para o catálogo e as últimas 24 h;
- rota `measurements` para a série;
- no máximo 10 `station_prefix_ids` por chamada.

Usa o núcleo de `add-weather-ingestion-alerta-rio` estendido por `extend-weather-core-sources`:
- `coletar_por_item`;
- `Definicao.max_bytes`;
- `ContratoQuebrado` (já em `fontes/base.py`).

## Goals / Non-Goals

**Goals:** coleta sem duplicar outras redes; quebra de contrato visível; tocar só `app/fontes/sibh.py`, os testes e fixtures e o bloco `# --- SIBH` do compose.

**Non-Goals:** piezômetros; equivalência por distância (change INMET); helper de contrato no núcleo.

## Decisions

### 1. Catálogo
- Vem de `measurements/now?station_type_id=<pluvio>&hours=24&show_all=true&serializer=complete&public=true`.
- O dono vem do próprio registro. A lista `SIBH_SKIP_OWNERS` (comparação sem caixa nem acentos) é aplicada em `estacoes()` e em `coletar()`, então o posto ignorado nem é registrado.
- A tarefa 1.2 mede o tamanho real da resposta. Se passar de 5 MB, cai para `hours=1` no catálogo ou declara `max_bytes` (até 50 MB).

### 2. Série
- Lotes de 10 prefixos por chamada, a 1 req/s.
- Cada lote é um item de `coletar_por_item`: um lote com erro da origem marca `degradada` e os demais seguem.

### 3. Validação de contrato
- Modelos pydantic estritos **no próprio adaptador**.
- `ValidationError` (ou JSON inválido) vira `ContratoQuebrado`, que já existe no núcleo. `coletar_por_item` não engole esse erro: a execução inteira termina em erro, nada é gravado, a saúde fica `falha` e `clima.coleta_execucao.erro` traz `ContratoQuebrado`.
- Alternativa descartada: helper genérico no núcleo. Teria só dois usuários (SIBH e FUNCEME), e em paralelo os dois o criariam.

### 4. Duplicatas
Só a lista de donos ignorados. A equivalência por distância chega com a change INMET e vale para as estações do SIBH descobertas depois do merge dela (o SIBH é mergeado antes).

### 5. Nível e tipos de posto
- O SIBH já entrega o nível em **cm** (medição de 2026-12-16: Paraíba do Sul em Lorena ~239, Itanhaém ~219); `NIVEL_PARA_CM = 1.0`, sem conversão.
- Alguns postos fluviométricos entregam cota absoluta (35 mil a 161 mil, ex.: Vargem 83883 ≈ 839 m) e há valor negativo (-29,9). O núcleo não tem faixa para `nivel_cm`, então o adaptador descarta `nivel_cm` fora de [-500, 5000] cm e registra um único log `sibh_nivel_fora_da_faixa` por execução (postos e valores, sem URL).
- A stratolit só coletava o tipo 2 (pluviométrico); aqui o catálogo também pede o tipo 1 (fluviométrico), como a spec exige.
- Tamanho medido de `measurements/now` (`hours=24`): tipo 2, 789 KB; tipo 1, 488 KB; abaixo de 5 MB, sem `max_bytes` próprio nem `hours=1`.

## Risks / Trade-offs

- [API muda sem aviso] → validação estrita, erro `ContratoQuebrado` registrado e teste com fixture real. Dono: tarefa 1.1.
- [Catálogo acima de 5 MB] → medição e fallback na tarefa 1.2.
- [Lista de donos incompleta gera duplicata] → `SIBH_SKIP_OWNERS` configurável; equivalência da change INMET para estações novas.
- [Cotas absolutas no lugar de nível] → o adaptador descarta `nivel_cm` fora de [-500, 5000] (decisão 5).
