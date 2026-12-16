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

- Novo adaptador `services/explant-weather-worker/app/fontes/ana.py` e fixtures XML. Variáveis já presentes no `.env.example` (`ANA_*`); a change acrescenta `ANA_ENABLED`, `ANA_CRON`, `ANA_RATE_POR_S`, `ANA_ORCAMENTO_S` e `ANA_JANELA_HORAS` sob a âncora `# --- ANA` do compose. `ANA_HIDROWEB_*` não entra no compose nem nas credenciais da fonte (a ANA é pública; o HidroWeb é só Could).
- Depende de `extend-weather-core-sources` (contexto com cursor, prazo e degradação, janela e orçamento por fonte, erro por item, teto por fonte), que depende de `add-weather-ingestion-alerta-rio` arquivada. Fase 1 em paralelo às outras fontes.

## Fora de escopo

- Séries históricas antigas do HidroWeb (só dados recentes da janela).
- Estações convencionais (não telemétricas).

## Métrica de sucesso

Em 24 h, toda estação telemétrica ativa da ANA é lida pelo menos uma vez, sem resposta 429 e sem execução que passe do orçamento.
