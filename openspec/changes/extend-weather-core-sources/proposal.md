# Proposal

## Why

As fontes ANA, CEMADEN, INMET, SIBH e FUNCEME (changes `add-weather-source-*`) precisam de coisas que o núcleo do `explant-weather-worker` ainda não oferece:
- estado que sobrevive entre execuções (cursor, catálogo de reserva, token em memória);
- janela e orçamento de tempo por fonte;
- POST e cabeçalhos nas requisições;
- saúde `degradada` sinalizada pelo próprio adaptador;
- tolerância a erro de um item só (estação ou lote);
- teto de resposta por fonte.

Sem um núcleo comum, as cinco changes editariam os mesmos arquivos (`registro.py`, `agendador.py`, `base.py`, `http.py`, testes do registro e compose) em worktrees paralelos, e o merge teria conflito na certa. Esta change entrega esse núcleo antes, para que cada fonte toque só os próprios arquivos.

## What Changes

**Must**
- Registro por descoberta: cada fonte declara a sua definição no próprio módulo em `app/fontes/`, e o registro as encontra na partida. Fonte nova não edita `registro.py`. (P1)
- Contexto da fonte entregue ao adaptador. Inclui:
  - cursor persistido em `clima.fonte_estado.cursor`, gravado também quando a coleta termina em erro (falha na gravação das leituras mantém o anterior);
  - memória por processo, que nunca vai ao banco;
  - prazo da coleta;
  - marca de degradação. (P2)
- Requisições com cabeçalhos e POST, sem cache para POST, pelo mesmo limitador por host. (P3)
- Janela e orçamento por fonte: `<FONTE>_JANELA_HORAS` (padrão `WEATHER_JANELA_HORAS`) e `<FONTE>_ORCAMENTO_S` (opcional, acima de 60 s). (P4)
- Teto de resposta por fonte, com padrão de 5 MB. (P5)
- Testes do registro selecionam a fonte pelo id, e não pela posição na lista. (P6)
- Compose com uma âncora de comentário por fonte no `environment:` do weather-worker. (P7)
- Erro por item: um item com falha da origem não derruba a execução. A saúde fica `degradada`, e a execução falha só se todos os itens falharem. Erro de autenticação e de contrato continuam abortando. (P8)

**Should**
- README com as variáveis por fonte novas (`_JANELA_HORAS`, `_ORCAMENTO_S`) e o plano de fases das fontes.

**Could**
- Nada.

Não altera o contrato público da API (simulation-api) nem os contratos de mensagens (`weather.*` v1). O status `degradada` já existe no `weather.source.health`.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities
- `weather-ingestion`: estado da fonte entre execuções, orçamento e janela por fonte, requisições com cabeçalho e POST, saúde degradada pelo adaptador, erro por item, teto por fonte e registro por módulo.

## Impact

- `services/explant-weather-worker/app/{registro.py,agendador.py,http.py,fontes/base.py,fontes/alertario.py}`, testes do worker e `docker-compose.yml` (só âncoras de comentário).
- Nenhuma migração: `clima.fonte_estado.cursor` (jsonb) já existe.
- **Depende de `add-weather-ingestion-alerta-rio` arquivada.** As changes `add-weather-source-*` passam a depender desta.

## Fora de escopo

- Qualquer adaptador novo (cada fonte tem a sua change).
- Campo `motivo` no `weather.source.health`: o motivo fica em `clima.coleta_execucao.erro` e no log.
- Filtro de segredos no logger compartilhado (`explant-shared`): o cliente HTTP já não registra URL, query nem cabeçalhos.
- Equivalência entre estações de fontes diferentes (change do INMET).

## Métrica de sucesso

- O Alerta Rio segue coletando sem regressão (suíte do worker verde e 1 h de compose sem erro).
- Uma fonte de teste declarada só num módulo novo de `app/fontes/` é agendada sem editar nenhum outro arquivo do núcleo.
