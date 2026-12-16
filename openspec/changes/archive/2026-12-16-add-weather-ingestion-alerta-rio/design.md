# Design

## Context

Ver proposal.md — Why. Reutiliza a base de `add-async-backbone` (D1–D8 daquele design: layout, envelope, catálogo, outbox, inbox e compose). A referência funcional é a stratolit-weather-api (Node), cujos adaptadores e transformers mostram endpoints, formatos e armadilhas das fontes; aqui a lógica é portada para Python, não copiada.

## Goals / Non-Goals

**Goals:**
- Núcleo de coleta em que uma fonte nova seja só um adaptador (um arquivo e uma fixture), sem tocar no núcleo.
- Taxa por host comprovadamente respeitada.

**Non-Goals:**
- Paralelizar fontes em processos separados (um processo assíncrono basta para o volume esperado).

## Decisions

### D1. Interface de fonte
Cada fonte implementa `Fonte` com:
- `id`, `requer_credencial`;
- `estacoes() -> list[EstacaoBruta]`;
- `coletar(janela) -> list[LeituraBruta]`.

O núcleo cuida do resto, em ordem: normalização (sentinelas, unidades, UTC), faixas físicas, agregação horária, upsert, outbox e saúde. Um adaptador nunca acessa banco nem broker. Alternativa descartada: herança com hooks, que acopla demais o adaptador ao núcleo.

### D2. HTTP limitado
- Um `httpx.AsyncClient` por host, com `aiolimiter` (token bucket em `<FONTE>_RATE_POR_S`).
- `tenacity` para retentativas: 3 tentativas, exponencial com jitter, só em 5xx, 429, timeout e erro de rede.
- O `Retry-After` vira um bloqueio do host até o instante indicado.
- Timeout de 60 s por fase e prazo total de 90 s por requisição (`asyncio.wait_for`; estouro é falha transitória).
- Corpo limitado a 5 MB (`MAX_BYTES`), lido em streaming: acima disso é `ErroFonte`, sem retentativa.
- Retentativa só em 429, 500, 502, 503 e 504; `Retry-After` não finito é ignorado.
- Limitador e bloqueio por `Retry-After` ficam num registro por host (netloc) compartilhado entre clientes: duas fontes no mesmo host não somam taxas, e vale a menor `<FONTE>_RATE_POR_S` entre elas.
- Cada requisição registra host, status e duração em log, o que permite verificar a taxa (cenário "Taxa respeitada").

### D3. Agendamento e estado
- APScheduler (AsyncIO) com um job por fonte (`<FONTE>_CRON`), `max_instances=1` e `coalesce=True`: se uma execução atrasar, não se acumulam execuções.
- O estado da fonte (falhas consecutivas, pausa até, cursor, último sucesso) fica em `clima.fonte_estado`, e por isso sobrevive a reinícios.
- Falha consecutiva = execução que termina em erro depois das retentativas do D2. Uma requisição que falha e é recuperada por retentativa não conta; a contagem zera na primeira execução sem erro.
- Limites inválidos: `WEATHER_CB_LIMITE`, `WEATHER_CB_PAUSA_MIN` e `WEATHER_JANELA_HORAS` precisam ser inteiros >= 1; `0` ou negativo falha na partida (nunca vira o padrão em silêncio). Variável vazia usa o padrão.
- Reaper na partida: toda `coleta_execucao` ainda `em_andamento` pertence a um processo que morreu; é fechada como `erro` ("interrompida") e cada uma conta como falha no circuit breaker, de modo que um crash loop acaba pausando a fonte.
- Trava de partida: a coleta imediata da partida não roda se a última execução da fonte começou há menos de 5 min (evita rajada de requisições em crash loop). As execuções do cron não têm a trava.

### D4. Esquema do explant-weather-db (schema `clima`, Alembic)
| Tabela | Conteúdo |
|---|---|
| `fonte` | catálogo de fontes |
| `estacao` | PK (fonte, codigo), nome, lat, lon, tipo, municipio, uf, metadados jsonb, atualizado_em |
| `observacao` | PK (fonte, codigo, hora_utc), variáveis do modelo canônico, qualidade, completa, recebido_em, hash; **particionada por mês**, com partições criadas 2 meses à frente por um job diário |
| `leitura_bruta_aux` | leituras brutas da janela, base da agregação de cada hora (D6); única por (fonte, codigo, instante, chave de leitura), onde a chave distingue acumulado móvel de leitura instantânea e as variáveis que ela traz; descartada após 48 h (ou janela + 1 h, se maior) |
| `coleta_execucao` | uma linha por execução de coleta |
| `fonte_estado` | estado persistente de cada fonte (D3) |
| `outbox` | mensagens pendentes de publicação |

Retenção: é por partição mensal. A rotina diária faz `DROP` da partição cujo mês inteiro terminou há mais de `WEATHER_RETENCAO_DIAS`; por isso um dado pode ficar guardado de `WEATHER_RETENCAO_DIAS` até cerca de 30 dias a mais. A mesma rotina apaga `leitura_bruta_aux` com mais de 48 h e `coleta_execucao` com mais de `WEATHER_RETENCAO_DIAS`.

Janela no núcleo: antes de gravar, o núcleo descarta (com log da contagem) as leituras cujo fim está fora de [agora − `WEATHER_JANELA_HORAS`, agora + 10 min]. Dado velho ou do futuro vindo da origem nunca cria partição nem reescreve hora fora da janela.

### D5. Upsert com detecção de mudança
`INSERT ... ON CONFLICT (fonte, codigo, hora_utc) DO UPDATE ... WHERE observacao.hash <> EXCLUDED.hash RETURNING *`. Só as linhas retornadas vão para a outbox, na mesma transação, agrupadas em lotes de até `WEATHER_LOTE_EVENTO` (500). Isso garante "Nada mudou" sem nenhuma comparação na aplicação.
- O hash cobre as variáveis canônicas, `qualidade` e `completa`. Assim a passagem de `completa: false` para `true` (cenário "Hora fechando") muda o hash e é republicada, mesmo com valores iguais.
- Os eventos `weather.station.discovered` entram na outbox antes das observações, na mesma transação (cenário "Estação nova").

### D6. Agregação horária
- A observação de cada hora afetada por uma coleta é recalculada sobre TODAS as leituras brutas daquela hora em `leitura_bruta_aux` (as da coleta atual, já gravadas, e as das coletas anteriores), na mesma transação do upsert. Assim um snapshot novo com variável ausente (`None`) não apaga o valor da hora, e a repetição do mesmo snapshot (mesma chave de leitura) não conta duas vezes. Leitura reenviada com a mesma chave e outro valor corrige a anterior.
- Toda execução também recalcula as horas da fonte com `completa = false` cujo fim já passou (`hora + 1 h <= agora`) e que ainda estão dentro do alcance das brutas guardadas. Assim a hora fecha (`completa: true`, republicada pelo hash) mesmo quando a estação já não envia leitura nessa hora.
- Chuva e radiação: soma das leituras da hora.
- Temperatura, umidade, pressão e vento: média.
- Direção do vento: média vetorial.
- Nível e vazão: última leitura.

Quando a origem já entrega o acumulado móvel de 60 min (caso do Alerta Rio, `h01`), o núcleo não soma:
- Leitura acumulada com fim t vai para a hora floor(t − 1 s). Ex.: fim 17:15 UTC → hora 17:00; fim 17:00 UTC → hora 16:00.
- Enquanto a hora está aberta, o valor é o acumulado móvel de 60 min (provisório, `completa: false`).
- O valor final é o da leitura com t mais próximo do fim da hora; com t exatamente no fim, o acumulado móvel coincide com a hora fechada.

### D7. Alerta Rio
- `GET https://alertario.rio.rj.gov.br/upload/xml/Chuvas.xml` devolve um *snapshot* corrente (não uma série), atualizado pela origem a cada 5 min. Uma requisição por coleta.
- Chuva: usa só `h01` (acumulado móvel de 60 min) e `hora` (fim da leitura, em BRT), com a regra do D6. `m05` e os demais acumulados são ignorados: `h01` já cobre coletas perdidas dentro da hora e evita dupla contagem.
- Estações `met`: usa só `temperatura`, `umidade` e `pressao`, com o mesmo `hora`.
- Estação: código `id`, `nome`, `localizacao.latitude/longitude`, tipo pelo atributo `type` (`met` = meteorológica, senão pluviométrica), município Rio de Janeiro, UF RJ, `bacia` em metadados.
- Parse com `defusedxml`, que rejeita DOCTYPE e entidades externas.
- Hora local UTC−3 fixa (sem horário de verão desde 2019).
- **Limitação:** como é um snapshot, uma hora sem nenhuma coleta não é recuperável pela janela sobreposta. A cadência de 15 min dá 4 chances por hora; buracos ficam visíveis como hora sem observação.

### D8. Projeção
- O projector assina `weather.#`.
- Tabelas em `leitura`: `estacao`, `observacao_horaria` e `fonte_saude`, cada uma com `occurred_at` da última versão aplicada. O upsert usa `WHERE leitura.occurred_at < EXCLUDED.occurred_at` (cenário "Versão antiga chega depois").
- `observacao_horaria` tem índice por (fonte, codigo, hora_utc) e por hora_utc, para as consultas da change 3.
- `observacao_horaria` não tem FK para `estacao`: a ordem entre mensagens não é garantida (D5 do backbone), e a projeção aceita observação de estação ainda não projetada.
- As tabelas novas são criadas pelo papel `explant_projector` e herdam os default privileges do schema `leitura` (D7 do backbone): SELECT para `explant_gateway` e `explant_climate`.

### D9. Sistema de agentes
Nova `kb-weather-sources`: endpoints, formatos, armadilhas por fonte e como adicionar uma fonte. Mapa: `weather-ingestion` → `kb-weather-sources`, `kb-messaging`, `kb-services`.

### D10. Contratos (v1) em `explant_shared.contratos`
Os três `weather.*` do catálogo (D4 do backbone) ganham modelos pydantic em `services/explant-shared`, usados pelo worker ao publicar e pelo projector ao consumir. Mensagem que não valida vai direto para a fila morta, sem retentativa e sem efeito na projeção (cenário "Mensagem malformada" do backbone).

| type | Payload |
|---|---|
| `weather.station.discovered` | `{fonte, codigo, nome, lat, lon, tipo, municipio, uf, metadados}` |
| `weather.observation.collected` | `{fonte, observacoes: [{codigo, hora_utc, <variáveis canônicas>, qualidade, completa}]}`, com no máximo `LOTE_MAXIMO` (500) observações |
| `weather.source.health` | `{fonte, nome, habilitada, status, ultimo_sucesso, execucao: {inicio, fim, requisicoes, gravadas, erros}}` |

- `LOTE_MAXIMO = 500` é fixo no contrato (não vem do ambiente); o produtor usa `lote_evento()` = `min(WEATHER_LOTE_EVENTO, LOTE_MAXIMO)`, então a variável só reduz o lote.
- Variáveis canônicas e unidades: as da spec (`chuva_mm`, `temperatura_c`, …); ausente é `null`. `hora_utc` é o início da hora, em ISO 8601 com `Z`.
- Fonte desabilitada publica `weather.source.health` com `habilitada: false` na partida do worker, status `desabilitada` e sem execução (`execucao: null`), para que a saúde fique visível na leitura.
- Mudança incompatível cria `version` 2 (regra do backbone).

## Risks / Trade-offs

- [Snapshot do Alerta Rio perde horas sem coleta] → cadência de 15 min e saúde da fonte expõe as execuções falhas.
- [Volume de `weather.observation.collected` com milhares de estações] → lotes de 500 e publicação só do que mudou.
- [Partição esquecida quebra inserts] → job diário cria partições com 2 meses de antecedência e a saúde acusa falha de insert.
- [XML hostil (XXE)] → `defusedxml` e cenário de teste.

**Plano de testes por risco:**
- **P0:** taxa e `Retry-After` com relógio falso; upsert idempotente; "Nada mudou" sem publicação.
- **P1:** faixas físicas; agregação; hora provisória; circuit breaker; XML malicioso; projeção fora de ordem.
- **P2:** retenção.

## Migration Plan

Tirar `explant-weather-worker` e `explant-weather-db` do profile `pendente`; `docker compose up -d` aplica as migrações na partida. Rollback: voltar os dois ao profile e `docker compose rm`.
