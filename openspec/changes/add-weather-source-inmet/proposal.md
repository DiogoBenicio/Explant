# Proposal

## Why

O INMET opera a rede oficial de cerca de 600 estações automáticas com temperatura, umidade, pressão, vento, radiação e chuva horários. É a fonte mais completa para ET0 e para o AquaCrop. O pedido também inclui a parceria INMET/Alerta Rio, que precisa ser identificada e deduplicada contra a fonte Alerta Rio.

## What Changes

**Must**
- Adaptador da fonte **INMET** (estações automáticas, `INMET_TOKEN`): catálogo e dados horários com todas as variáveis meteorológicas.
- Identificar o endpoint da **parceria INMET/Alerta Rio**. Se houver acesso, criar a fonte `inmet-alertario`. Uma estação física presente nela e na fonte `alertario` é **vinculada** (equivalência), para não ser contada duas vezes.

**Should**
- Se a parceria não tiver endpoint acessível, a fonte fica desabilitada (`INMET_ALERTARIO_ENABLED=false`) e o achado é registrado nas lacunas, sem bloquear o INMET.

**Could**
- Nada.

Não altera o contrato público da API (simulation-api).

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities
- `weather-ingestion`: novos requisitos da fonte INMET, da parceria INMET/Alerta Rio e da equivalência entre estações de fontes diferentes.

## Impact

- Novo adaptador em `services/explant-weather-worker/`; o evento `weather.station.discovered` ganha o campo opcional `equivalente_a` (compatível, sem nova versão).
- **O usuário precisa solicitar o token ao INMET** e preencher `INMET_TOKEN`; o endpoint da parceria vai em `INMET_ALERTARIO_URL`.
- Depende de `add-weather-ingestion-alerta-rio`.

## Fora de escopo

- Estações convencionais do INMET e previsão.
- Deduplicação nas rotas de consulta (a change 3 expõe as duas fontes; filtrar por `equivalente_a` fica para uma change futura).

## Métrica de sucesso

Com token válido, em 24 h toda estação automática ativa do INMET tem as horas fechadas projetadas, com radiação em MJ/m² e sem resposta 429.
