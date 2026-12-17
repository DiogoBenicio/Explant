# Arquitetura do Explant

Resumo dos módulos e de como eles se falam. Os diagramas C4 (contêineres e componentes de cada módulo) estão em [architecture-diagram.html](architecture-diagram.html). Fonte de verdade: `openspec/roadmap.md` e os `design.md` em `openspec/changes/`.

## Hoje e depois

- **Hoje (síncrono):** `explant-web` → proxy CORS local → `proj-lambda` (AquaCrop) → NASA POWER. O navegador espera a resposta.
- **Roadmap (assíncrono):** microserviços Python em `docker compose` que só se falam por RabbitMQ. A simulação responde `202` na hora e o resultado chega ao navegador por SSE. A Lambda continua intacta até uma change futura desligá-la.

## Módulos

| Módulo | Papel | Change | Situação |
|---|---|---|---|
| `explant-web` | Jogo no navegador: formulário, gráfico, score, Fazendinha | — / 7 | Existe; a 7 (implementada, conferência na página pendente) troca a chamada da API |
| `proj-lambda` | Clima da NASA POWER + AquaCrop numa só invocação | — | Existe, intocada |
| `explant-proxy-nginx` | Única porta aberta: estáticos, `/api/`, SSE, limite por IP | 1 | Pronto |
| `explant-gateway-api` | FastAPI: lê a projeção, grava comandos, entrega SSE | 1, 3, 6 | Pronto (saúde, clima e simulação com SSE) |
| `explant-mensageria-broker` | RabbitMQ: comandos, eventos, retry e fila morta | 1 | Pronto |
| `explant-database` | PostgreSQL: um schema por serviço + projeção `leitura` | 1 | Pronto |
| `explant-projector-worker` | Único que escreve em `leitura` | 1, 2 | Pronto (pings e clima) |
| `explant-weather-worker` + `explant-weather-db` | Coleta horária das estações (Alerta Rio, ANA, CEMADEN, INMET, SIBH, FUNCEME) | 2, 4.0, 4a–4e | Alerta Rio pronto; demais implementadas, verificação pendente |
| `explant-climate-worker` | Série diária e ET0: estações próximas, NASA POWER quando faltar | 5 | Pronto |
| `explant-simulation-worker` | Saga da simulação e AquaCrop | 6 | Pronto |
| `explant-shared` | Biblioteca comum: envelope, contratos, outbox, inbox, retry, logs, geo | 1, 3 | Pronto |

## Simulação (assíncrona)

1. O navegador faz `POST /api/simulations`; o gateway valida, grava `simulation.run` na outbox e responde `202 {id}`.
2. O navegador abre `GET /api/simulations/{id}/events` (SSE).
3. O simulation-worker abre a saga e pede `climate.series.build`.
4. O climate-worker monta a série e responde `climate.series.ready` (ou `failed`).
5. O simulation-worker roda o AquaCrop e publica `simulation.completed` (ou `failed`, inclusive por prazo vencido).
6. O gateway repassa o evento pelo SSE; o projector grava o estado em `leitura`. Toda simulação termina em até 180 s (o gateway responde `tempo_esgotado` 30 s depois, se nada chegar); cada IP tem no máximo 3 simulações em andamento.

## Dados climáticos

O weather-worker coleta cada fonte no seu agendamento, respeitando o limite de cada host, e grava no `explant-weather-db`. Só o que mudou vira evento `weather.*`; o projector leva isso para `leitura`, de onde leem o gateway (`/api/sources`, `/api/stations`, `/api/stations/nearest`, `/api/observations`, `/api/observations/latest`) e o climate-worker. Fonte sem credencial fica em `sem_credencial`, sem coletar.

## Regras que valem para todos

- **Só mensageria entre serviços:** nenhum serviço lê o banco de outro; leituras vêm da projeção (CQRS).
- **Outbox em quem publica, inbox em quem consome:** nada se perde com o broker fora, e mensagem repetida não tem efeito duplo.
- **Falhas:** retry com atraso (5 s, 30 s, 5 min) e depois fila morta; mensagem malformada vai direto para a fila morta.
- **Ordem não garantida:** todo consumidor faz upsert comparando `occurred_at`.
- **Nomes:** `explant-<nome>-<tipo>`, com tipo ∈ api, worker, db, broker, proxy, web.
