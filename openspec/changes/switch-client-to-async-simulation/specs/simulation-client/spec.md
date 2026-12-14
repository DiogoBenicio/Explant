# Spec Delta

## MODIFIED Requirements

### Requirement: Chamada resiliente à API
A interface SHALL enviar o pedido de simulação por POST JSON a `/api/simulations` (mesma origem da página) com timeout de 15 s por tentativa e até 3 novas tentativas com espera exponencial de 600 ms × 2^n, respeitando `Retry-After` quando presente. Com resposta 202, acompanha o resultado pelo endereço de eventos indicado na resposta.

#### Scenario: Erro 503 temporário
- **WHEN** a primeira tentativa de envio recebe 503 e a segunda 202
- **THEN** o status mostra "Tentando novamente (1/3)..." e a interface passa a acompanhar a simulação aceita

#### Scenario: Erro não recuperável
- **WHEN** o gateway responde 400
- **THEN** nenhuma nova tentativa é feita e a mensagem de erro do gateway é exibida

### Requirement: Política de novas tentativas
Novas tentativas MUST ocorrer apenas no envio do pedido e só para status 5xx, 429, timeout ou falha de rede; demais status HTTP de erro encerram a chamada imediatamente. A espera pelo resultado não gera novos pedidos.

#### Scenario: Timeout
- **WHEN** uma tentativa de envio excede 15 s
- **THEN** ela é abortada e o status mostra "Timeout. Repetindo (n/3)..."

#### Scenario: Espera longa não repete o pedido
- **WHEN** a simulação aceita leva 90 s para terminar
- **THEN** a interface aguarda pelos eventos sem enviar outro pedido

## ADDED Requirements

### Requirement: Progresso da simulação assíncrona
Enquanto a simulação roda, a interface SHALL mostrar, numa região anunciada a leitores de tela (`aria-live="polite"`), "Na fila..." para `recebida`, "Buscando clima..." para `clima_solicitado` e "Simulando..." para `simulando`, com o botão de simular desabilitado até o fim.

#### Scenario: Etapas visíveis
- **WHEN** o gateway emite os estados `recebida`, `clima_solicitado` e `simulando`
- **THEN** o status exibe as três mensagens na ordem e o botão fica desabilitado

#### Scenario: Conclusão
- **WHEN** chega o evento `completed`
- **THEN** o botão é reabilitado e os resultados são exibidos pelo mesmo fluxo de exibição, score e conquistas de hoje

#### Scenario: Conexão de eventos cai
- **WHEN** a conexão de eventos cai no meio da simulação
- **THEN** o navegador reconecta e a interface continua do estado em que estava, sem repetir mensagens

### Requirement: Falha da simulação assíncrona
Ao receber `failed`, a interface SHALL exibir a mensagem do motivo: `parametros_invalidos` → o `error` recebido; `clima_indisponivel` → "Dados climáticos indisponíveis para esse período."; `tempo_esgotado` → "A simulação demorou demais. Tente novamente."; `erro_interno` → "Erro no servidor. Tente novamente.".

#### Scenario: Parâmetros inválidos
- **WHEN** a simulação falha com motivo `parametros_invalidos`
- **THEN** a mensagem recebida é exibida e os dados de demonstração não são usados

#### Scenario: Clima indisponível
- **WHEN** a simulação falha com motivo `clima_indisponivel`
- **THEN** a mensagem de clima indisponível é exibida e a interface segue a regra de API indisponível do requisito de dados de demonstração

#### Scenario: Sem resposta em 200 s
- **WHEN** nenhum evento final chega em 200 s após o 202
- **THEN** a interface trata como `tempo_esgotado`, exibe a mensagem correspondente e fecha a conexão de eventos
