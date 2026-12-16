# Tasks

## 1. Banco e compose

- [x] 1.1 [backend] Migrações Alembic do schema `clima` (D4) com partição mensal e job de criação antecipada; verificar com `alembic upgrade head` em banco limpo e a existência das partições do mês atual e dos 2 seguintes
- [x] 1.2 [backend] Tirar `explant-weather-worker` e `explant-weather-db` do profile `pendente` no compose; verificar com `docker compose up -d` e os dois saudáveis

## 2. Núcleo de coleta

- [x] 2.0 [backend] Modelos pydantic dos três `weather.*` (v1) em `services/explant-shared`, `explant_shared.contratos` (D10); verificar com testes de mensagem válida e malformada de cada tipo, incluindo lote acima de `WEATHER_LOTE_EVENTO` e saúde com `habilitada: false` e status `desabilitada`
- [x] 2.1 [backend] Cliente HTTP limitado por host (D2): token bucket, `Retry-After`, retentativa com jitter e log por requisição; verificar com testes dos cenários "Origem pede espera" e "Taxa respeitada" (relógio falso)
- [x] 2.2 [backend] Normalização, sentinelas, faixas físicas e agregação horária (D6); verificar com testes dos cenários "Leituras de 15 min agregadas", "Código sentinela da origem", "Chuva negativa" e "Hora fechando"
- [x] 2.3 [backend] Upsert com hash (variáveis canônicas, `qualidade` e `completa`) e outbox em lotes (D5), além de `weather.station.discovered`; eventos de estação entram na outbox antes das observações, na mesma transação; verificar com testes dos cenários "Coleta repetida", "Dado atrasado", "Nada mudou", "Estação nova" e "Hora fechando" do lado da publicação (a passagem para `completa: true` é republicada)
- [x] 2.4 [backend] Interface Fonte (D1) e registro de fontes; um adaptador não importa banco nem broker; agendador por fonte, estado persistente, circuit breaker (falha consecutiva conforme D3), credenciais ausentes e saúde (D3, D10); verificar com testes dos cenários "Fonte desabilitada", "Saúde de fonte desabilitada", "Token vazio", "Erro de autenticação", "Origem fora do ar" e "Execução bem-sucedida"
- [x] 2.5 [backend] Rotina de retenção por partição, mais a limpeza de `leitura_bruta_aux` (> 48 h) e `coleta_execucao` (> `WEATHER_RETENCAO_DIAS`) (D4); verificar com o teste do cenário "Dado vencido" e com linhas vencidas e recentes das duas tabelas auxiliares

## 3. Fonte Alerta Rio

- [x] 3.1 [backend] Adaptador Alerta Rio (D7, regra de hora do D6), portando a lógica de `AlertaRioAdapter.js`, `transformers/alertarioTransformer.js` e `helpers/externalNormalization.js` da stratolit (`/git-stratolit/stratolit-weather-api/src/adapters/out/external/`), sem `m05`; fixture XML capturada do endpoint público (dados públicos, sem anonimizar); verificar com testes dos cenários "Leitura do XML", "Leitura no fim da hora" e "XML malicioso"

## 4. Projeção

- [x] 4.1 [backend] Projector: tabelas `leitura.estacao`, `observacao_horaria` e `fonte_saude` com upsert por `occurred_at`, sem FK de observação para estação (D8), consumindo os contratos do D10; verificar com testes dos cenários "Lote projetado", "Evento duplicado" e "Versão antiga chega depois", com observação de estação ainda não projetada, e com SELECT por `explant_gateway` e `explant_climate` nas tabelas novas (default privileges)

## 5. Verificação e documentação

- [x] 5.1 [testes] Verificação integrada: compose de pé por 2 h com Alerta Rio habilitado; conferir horas no `explant-database`, zero 429 nos logs e zero duplicatas por (fonte, estação, hora); registrar o resultado no fim deste arquivo
- [x] 5.2 [docs] README (seção de coleta: fontes, variáveis do `.env`, como ver a saúde); verificar com a revisão do reviewer

## 6. Atualizar micro skills

- [x] 6.1 [docs] knowledge-curator no modo bootstrap cria `kb-weather-sources` (≤ 40 linhas) a partir do núcleo e do adaptador Alerta Rio; verificar com o script de verificação com código 0
- [x] 6.2 [docs] Specs aplicadas pelo archive (o script de verificação aceita a capability de change ativa no mapa; sincronizar antes duplicaria os ADDED no archive); verificar depois do archive com `openspec validate --specs --strict`
- [x] 6.3 [docs] `config.yaml` (capability `weather-ingestion`) e linha do mapa do CLAUDE.md, sem crases na coluna capability: `weather-ingestion | kb-weather-sources, kb-messaging, kb-services` (D9); verificar com `.claude/scripts/check-agent-system.sh` com código 0
- [x] 6.4 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Resultado da verificação 5.1

Rodada de 2 h (2026-12-16, 10:11 → 12:12 -03), volumes novos, só Alerta Rio, medições a cada 30 min:
- 9 execuções `ok`, `clima.fonte_estado` `alertario|ok|0`, saúde `alertario|t|ok`; 7 containers `healthy` em todas as medições.
- HTTP: 9 respostas 200, **zero 429**; nenhum erro ou aviso no worker nem no projector.
- Outbox do clima: 0 pendentes, 51 enviadas; `projector.events.dlq` 0.
- `leitura.observacao_horaria`: 33 estações × 3 horas (12:00, 13:00, 14:00 UTC) = 99 linhas, todas completas; `clima.observacao` 99.
- **Zero duplicatas** por (fonte, estação, hora).

## Lacunas de contexto
- (3.1) O XML real do Alerta Rio difere da referência da stratolit: `hora` e a raiz em ISO com "T", e valores ausentes como a string `"None"`; fixture real em `services/explant-weather-worker/tests/fixtures/alertario.xml` (33 estações, capturada em 2026-12-14).
- (3.1) O adaptador devolve o instante bruto; a regra floor(t − 1 s) é do núcleo (`app/normalizacao.py`).
- (2.2) Decisões fora da spec: `qualidade` `ok` no caso normal; faixa da direção do vento 0–360; sentinelas `-9999`, `-999`, `9999` (sem `999`, pressão plausível); valores arredondados a 4 casas antes do hash.
- (2.1) `aiolimiter` usa `loop.time` e não aceita relógio injetado: o teste "Taxa respeitada" usa tempo real (taxa alta, poucas requisições). Testes HTTP usam `respx` (só no stage `teste`).
- (4.1) Tabelas `leitura.estacao`, `leitura.observacao_horaria` (PK fonte, codigo, hora_utc; sem FK) e `leitura.fonte_saude` (com `occurred_at`); fila `projector.events` liga `weather.#`; testes também leem `TESTE_PG_GATEWAY_DSN` e `TESTE_PG_CLIMATE_DSN`.
- (1.1) Schema `clima`: `observacao` particionada por mês (`clima.observacao_pAAAAMM`), sem partição DEFAULT (hora sem partição falha; `clima.criar_particao(date)`); sem FKs; DDL plpgsql via `exec_driver_sql`. Testes de banco leem `TESTE_WEATHER_PG_DSN`. O compose do weather-worker ganhou `target`/tag por `EXPLANT_BUILD_TARGET`.
- (2.3) `gravar_coleta` deduplica (codigo, hora) no mesmo chamado (última vence) porque o `ON CONFLICT` não aceita a mesma chave duas vezes; `publicadas` conta observações, não eventos.
- (2.4) `ALERTARIO_URL` faltava no `.env.example` e no compose (o adaptador a exige); acrescentada com o padrão do D7. A primeira coleta roda na partida, sem esperar o cron; a pausa do breaker sobrevive a reinício; saúde publicada a cada execução.
- (2.4) Sem o projector no ar, o relay do weather loga `relay_sem_rota` (nenhuma fila ligada a `weather.#` ainda) e as mensagens ficam na outbox até o projector declarar a fila.
- (revisão) `gravar_coleta(sm, fonte, estacoes, leituras, agora, correlation_id)` recebe brutas: grava em `clima.leitura_bruta_aux` (chave única fonte, codigo, instante, chave de leitura; migração 0002), recalcula as horas afetadas e as provisórias vencidas dentro do alcance das brutas (`aux_horas()`), e publica só o que mudou de hash. Filtro de janela no núcleo; reaper e trava de 5 min na partida; `ClienteHttp` com teto de 5 MB, prazo total de 90 s e limitador por host compartilhado (`reiniciar_limites()` em fixture autouse); `LOTE_MAXIMO`/`lote_evento()` no contrato.
