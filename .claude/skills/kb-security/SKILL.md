---
name: kb-security
description: Superfície de ataque e riscos de segurança e custo (Function URL pública, CORS, validação, vazamento de erro, XSS). Carregue em revisão ou tarefa sensível.
---

# Segurança

Fontes: `proj-lambda/lambda_function.py`, `explant-web/app.js`, `explant-web/proxy.py`, `README.md` (Function URL)

## Superfície
- Function URL **pública**, sem autenticação (`auth-type NONE`), CORS `*`, sem rate limit nem WAF.
- Cada chamada consome Lambda até o limite de tempo e memória (`kb-deploy`) e uma chamada à NASA. **Abuso = custo** (e cota da NASA).
- Sem segredos: a NASA POWER não exige chave. A URL da Lambda é pública por design. Não há `.env` na Lambda.

## Serviços assíncronos (`services/`)
- Borda nginx (`default.conf.template`): `limit_req` por IP é a única mitigação do ping público; erros da borda saem em JSON.
- Senhas do `.env` alfanuméricas, pois vão em URL (AMQP/DSN). Papéis de banco por schema (`01-papeis-e-schemas.sh`). `.dockerignore` exclui `**/.env`.

- Rotas de clima (`/api/*`, leitura): parâmetros validados na rota (texto ≤ 64 imprimível, inteiros só ASCII, `nan`/`inf` rejeitados), consulta com `READ ONLY` e timeout 2 s (503), docs só com `EXPLANT_API_DOCS=true` (`kb-services`).
- Simulação assíncrona: `POST /api/simulations` limita simulações não finais por IP (`SIMULATION_MAX_EM_ANDAMENTO_POR_IP`, 3; 429 `Muitas simulações em andamento`); o gateway guarda só `ip_hash` em `gateway.simulacao_pedido` (migração 0003), não o IP. SSE: 200 conexões por réplica (`SIMULATION_SSE_MAX_CONEXOES`, 503) e 10 por IP na borda (429).

## Fraquezas conhecidas
- Validação parcial: `crop`, `agua`, `daily` e `dt_f > dt_i` são validados (400); faltam limite de intervalo de `dt_i`/`dt_f` (período enorme = execução longa) e tipo de `regiao` (`true` → região 1).
- Erros 500 e 502 vazam detalhe interno no campo `details` (formato: `kb-api-contract`); o proxy agora repassa o corpo da Lambda ao navegador.
- `debugLog` (app.js:16) concatena dados da resposta em `innerHTML` → XSS se a resposta for manipulada.
- O proxy de dev (`TCPServer`, uma conexão por vez, timeout 300 s) serve **todo o diretório atual** via `SimpleHTTPRequestHandler`; usar só em localhost.
- `localStorage` é editável pelo usuário: score e conquistas não são confiáveis (aceitável, porque são só locais).

## Classes de borda para revisão
Corpo não JSON ou vazio · `regiao` texto/negativo/float · datas invertidas, futuras, malformadas ou com intervalo de anos · `agua` fora de FC/WP/SAT · cultura inexistente · NASA lenta, fora ou com valor ausente (`kb-nasa-power`) · simulação sem colheita · resposta grande no modo diário.

## Regras
- Mudança que amplia superfície (novo endpoint, origem, parâmetro) exige cenário de abuso na spec.
- Nunca registrar nem devolver stack trace ao cliente em código novo.
- Coleta externa (weather-worker): `ClienteHttp` limita resposta a 5 MB, prazo 90 s e taxa por host; XML via `defusedxml`; credencial nunca em log/outbox (`kb-weather-sources`).
