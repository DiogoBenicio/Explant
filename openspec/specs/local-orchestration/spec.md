# local-orchestration Specification

## Purpose

Define como todos os containers do Explant assíncrono são declarados, configurados e expostos numa única orquestração local, com uma borda HTTP única.

## Requirements

### Requirement: Orquestração única
O repositório SHALL ter um único arquivo de orquestração na raiz que declara todos os containers da iniciativa com nomes no padrão `explant-<nome>-<tipo>`. Containers sem implementação ficam num profile `pendente` e não sobem na subida padrão.

#### Scenario: Subida padrão
- **WHEN** o desenvolvedor executa `docker compose up -d` sem profile e com um `.env` completo
- **THEN** todos os containers fora do profile `pendente` sobem e ficam saudáveis em até 120 s

#### Scenario: Container pendente
- **WHEN** os serviços declarados são listados
- **THEN** os containers ainda não implementados aparecem declarados, mas não sobem sem `--profile pendente`

### Requirement: Configuração por ambiente
Senhas, credenciais e parâmetros SHALL vir de variáveis de ambiente lidas do `.env`. O `.env.example` versionado lista todas as variáveis sem valores secretos; o `.env` não é versionado.

#### Scenario: Variável obrigatória ausente
- **WHEN** o compose é iniciado sem uma senha obrigatória definida
- **THEN** a subida falha antes de criar containers, com mensagem que nomeia a variável ausente

#### Scenario: Segredo fora do git
- **WHEN** o `.env` existe na raiz
- **THEN** o git o ignora e ele não aparece em `git status`

### Requirement: Portas expostas
Só a borda HTTP SHALL ser publicada em todas as interfaces. Bancos e painel do broker são publicados só em `127.0.0.1`; os demais containers ficam só na rede interna.

#### Scenario: Banco fora da rede externa
- **WHEN** outra máquina da rede tenta conectar na porta do `explant-database`
- **THEN** a conexão é recusada

### Requirement: Borda HTTP
A borda SHALL servir o frontend em `/` e encaminhar `/api/` ao gateway na mesma origem, sem exigir cabeçalhos CORS. Se o gateway estiver fora, responde 502 com `{"error": "Gateway indisponível"}`.

#### Scenario: Página e API na mesma origem
- **WHEN** o navegador abre `http://localhost:<EXPLANT_HTTP_PORT>/` e a página chama `/api/health`
- **THEN** a página é servida e a chamada é atendida pelo gateway sem preflight CORS

#### Scenario: Gateway fora
- **WHEN** o gateway está parado e o navegador chama `/api/health`
- **THEN** a borda responde 502 com `{"error": "Gateway indisponível"}`

### Requirement: Limite de requisições na borda
A borda SHALL limitar cada IP a `EXPLANT_RATE_LIMIT_POR_MIN` requisições por minuto em `/api/` (padrão 60, rajada de 20); o excedente recebe 429 com `{"error": "Muitas requisições"}`.

#### Scenario: Rajada acima do limite
- **WHEN** um IP envia 100 requisições a `/api/health` em 10 s
- **THEN** parte delas recebe 429 e as demais são atendidas

### Requirement: SSE pela borda
Respostas `text/event-stream` SHALL atravessar a borda sem buffer: cada evento chega ao navegador em até 1 s após o gateway emiti-lo, e a conexão fica aberta por até 15 min.

#### Scenario: Evento sem atraso
- **WHEN** o gateway emite um evento SSE numa conexão aberta pela borda
- **THEN** o navegador o recebe em até 1 s
