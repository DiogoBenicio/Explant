# Tasks

## 1. Banco e compose

- [ ] 1.1 [backend] Migrações Alembic do schema `clima` (D4) com partição mensal e job de criação antecipada; verificar com `alembic upgrade head` em banco limpo e a existência das partições do mês atual e dos 2 seguintes
- [ ] 1.2 [backend] Tirar `explant-weather-worker` e `explant-weather-db` do profile `pendente` no compose; verificar com `docker compose up -d` e os dois saudáveis

## 2. Núcleo de coleta

- [ ] 2.0 [backend] Modelos pydantic dos três `weather.*` (v1) em `services/explant-shared`, `explant_shared.contratos` (D10); verificar com testes de mensagem válida e malformada de cada tipo, incluindo lote acima de `WEATHER_LOTE_EVENTO` e saúde com `habilitada: false` e status `desabilitada`
- [ ] 2.1 [backend] Cliente HTTP limitado por host (D2): token bucket, `Retry-After`, retentativa com jitter e log por requisição; verificar com testes dos cenários "Origem pede espera" e "Taxa respeitada" (relógio falso)
- [ ] 2.2 [backend] Normalização, sentinelas, faixas físicas e agregação horária (D6); verificar com testes dos cenários "Leituras de 15 min agregadas", "Código sentinela da origem", "Chuva negativa" e "Hora fechando"
- [ ] 2.3 [backend] Upsert com hash (variáveis canônicas, `qualidade` e `completa`) e outbox em lotes (D5), além de `weather.station.discovered`; eventos de estação entram na outbox antes das observações, na mesma transação; verificar com testes dos cenários "Coleta repetida", "Dado atrasado", "Nada mudou", "Estação nova" e "Hora fechando" do lado da publicação (a passagem para `completa: true` é republicada)
- [ ] 2.4 [backend] Interface Fonte (D1) e registro de fontes; um adaptador não importa banco nem broker; agendador por fonte, estado persistente, circuit breaker (falha consecutiva conforme D3), credenciais ausentes e saúde (D3, D10); verificar com testes dos cenários "Fonte desabilitada", "Saúde de fonte desabilitada", "Token vazio", "Erro de autenticação", "Origem fora do ar" e "Execução bem-sucedida"
- [ ] 2.5 [backend] Rotina de retenção por partição, mais a limpeza de `leitura_bruta_aux` (> 48 h) e `coleta_execucao` (> `WEATHER_RETENCAO_DIAS`) (D4); verificar com o teste do cenário "Dado vencido" e com linhas vencidas e recentes das duas tabelas auxiliares

## 3. Fonte Alerta Rio

- [ ] 3.1 [backend] Adaptador Alerta Rio (D7, regra de hora do D6), portando a lógica de `AlertaRioAdapter.js`, `transformers/alertarioTransformer.js` e `helpers/externalNormalization.js` da stratolit (`/git-stratolit/stratolit-weather-api/src/adapters/out/external/`), sem `m05`; fixture XML capturada do endpoint público (dados públicos, sem anonimizar); verificar com testes dos cenários "Leitura do XML", "Leitura no fim da hora" e "XML malicioso"

## 4. Projeção

- [ ] 4.1 [backend] Projector: tabelas `leitura.estacao`, `observacao_horaria` e `fonte_saude` com upsert por `occurred_at`, sem FK de observação para estação (D8), consumindo os contratos do D10; verificar com testes dos cenários "Lote projetado", "Evento duplicado" e "Versão antiga chega depois", com observação de estação ainda não projetada, e com SELECT por `explant_gateway` e `explant_climate` nas tabelas novas (default privileges)

## 5. Verificação e documentação

- [ ] 5.1 [testes] Verificação integrada: compose de pé por 2 h com Alerta Rio habilitado; conferir horas no `explant-database`, zero 429 nos logs e zero duplicatas por (fonte, estação, hora); registrar o resultado no fim deste arquivo
- [ ] 5.2 [docs] README (seção de coleta: fontes, variáveis do `.env`, como ver a saúde); verificar com a revisão do reviewer

## 6. Atualizar micro skills

- [ ] 6.1 [docs] knowledge-curator no modo bootstrap cria `kb-weather-sources` (≤ 40 linhas) a partir do núcleo e do adaptador Alerta Rio; verificar com o script de verificação com código 0
- [ ] 6.2 [docs] Rodar `openspec-sync-specs` desta change (`weather-ingestion` passa a existir em `openspec/specs/` e `read-projection` recebe os requisitos novos); verificar com `openspec validate --specs --strict`
- [ ] 6.3 [docs] `config.yaml` (capability `weather-ingestion`) e linha do mapa do CLAUDE.md, sem crases na coluna capability: `weather-ingestion | kb-weather-sources, kb-messaging, kb-services` (D9); verificar com `.claude/scripts/check-agent-system.sh` com código 0
- [ ] 6.4 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
