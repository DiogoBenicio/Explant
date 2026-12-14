# Proposal

## Why

O CEMADEN tem a maior rede de pluviômetros automáticos do país (cerca de 2.700, leitura a cada 10 min), essencial para chuva local recente. O acesso exige cadastro e token temporário, por isso a renovação e a proteção da credencial precisam ser robustas.

## What Changes

**Must**
- Adaptador da fonte **CEMADEN** (PED): autentica com `CEMADEN_EMAIL`/`CEMADEN_PASSWORD`, obtém token temporário, renova antes de expirar e repete uma vez em 401/403.
- Pluviômetros por UF (`CEMADEN_UFS`, vazio = todas) convertidos para chuva horária.
- Credencial ausente → fonte `sem_credencial`, sem requisições (requisito geral da change 2).

**Should**
- Um só pedido de token por vez, mesmo com coletas concorrentes.

**Could**
- Nada.

Não altera o contrato público da API (simulation-api).

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities
- `weather-ingestion`: novo requisito da fonte CEMADEN e da renovação do token.

## Impact

- Novo adaptador em `services/explant-weather-worker/`. Variáveis já no `.env.example` (`CEMADEN_*`); **o usuário precisa preencher e-mail e senha do cadastro na PED**.
- Depende de `add-weather-ingestion-alerta-rio`.

## Fora de escopo

- Umidade do solo e estações hidrológicas do CEMADEN (só pluviômetros).
- Cadastro na PED (feito pelo usuário).

## Métrica de sucesso

Com credencial válida, em 24 h todas as UFs configuradas têm chuva horária projetada, sem nenhum log contendo e-mail, senha ou token, e com no máximo um pedido de token a cada período de validade.
