# Proposal

## Why

A ANA mantém milhares de estações telemétricas de chuva, nível e vazão de rios no país inteiro, com acesso público. Coletá-las amplia muito a cobertura da base e traz variáveis hidrológicas que nenhuma outra fonte entrega.

## What Changes

**Must**
- Adaptador da fonte **ANA** (telemetria pública, sem credencial): catálogo de estações telemétricas e dados de chuva, nível e vazão convertidos para o modelo horário canônico.
- Varredura em ciclos: como não dá para ler todas as estações a cada hora sem ultrapassar o limite, cada execução tem orçamento de tempo (`ANA_ORCAMENTO_S`) e continua de onde a anterior parou (cursor).
- Estação sem dados há muito tempo é pulada temporariamente, para não gastar o orçamento.

**Should**
- Catálogo guardado por 7 dias como reserva, para sobreviver a quedas da ANA.

**Could**
- Uso do HidroWebService REST quando `ANA_HIDROWEB_USER`/`ANA_HIDROWEB_PASSWORD` estiverem preenchidos (fica preparado, não implementado aqui).

Não altera o contrato público da API (simulation-api).

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities
- `weather-ingestion`: novo requisito da fonte ANA.

## Impact

- Novo adaptador em `services/explant-weather-worker/` e fixture XML. Variáveis já presentes no `.env.example` (`ANA_*`).
- Depende de `add-weather-ingestion-alerta-rio`. Pode correr em paralelo às outras fontes.

## Fora de escopo

- Séries históricas antigas do HidroWeb (só dados recentes da janela).
- Estações convencionais (não telemétricas).

## Métrica de sucesso

Em 24 h, toda estação telemétrica ativa da ANA é lida pelo menos uma vez, sem resposta 429 e sem execução que passe do orçamento.
