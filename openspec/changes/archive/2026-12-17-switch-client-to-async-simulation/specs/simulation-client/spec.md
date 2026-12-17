# Spec Delta

## MODIFIED Requirements

### Requirement: Chamada resiliente à API
A interface SHALL enviar o pedido de simulação por POST JSON ao caminho relativo `/api/simulations` (mesma origem da página) com timeout de 15 s por tentativa e até 3 novas tentativas com espera exponencial de 600 ms × 2^n, respeitando `Retry-After` quando presente. Com resposta 202, acompanha o resultado pelo endereço de eventos (`eventos`) indicado na resposta.

#### Scenario: Erro 503 temporário
- **WHEN** a primeira tentativa de envio recebe 503 e a segunda 202
- **THEN** o status mostra "Tentando novamente (1/3)..." e a interface passa a acompanhar a simulação aceita

#### Scenario: Erro não recuperável
- **WHEN** o gateway responde 400 com `{"error": "Região 99 não existe..."}`
- **THEN** nenhuma nova tentativa é feita, o status exibe o texto de `error` em estilo de erro, os dados de demonstração não são usados e o botão de simular é reabilitado

### Requirement: Política de novas tentativas
Novas tentativas MUST ocorrer apenas no envio do pedido e só para status 5xx, 429, timeout ou falha de rede; demais status HTTP de erro encerram a chamada imediatamente. A espera pelo resultado MUST NOT gerar novos pedidos.

#### Scenario: Timeout
- **WHEN** uma tentativa de envio excede 15 s
- **THEN** ela é abortada e o status mostra "Timeout. Repetindo (n/3)..."

#### Scenario: Espera longa não repete o pedido
- **WHEN** a simulação aceita leva 90 s para terminar
- **THEN** a interface aguarda pelos eventos sem enviar outro POST a `/api/simulations`

### Requirement: Dados de demonstração quando a API falha
Em falha que não seja de validação (envio esgotado ou com status de erro diferente de 400, falha da simulação com motivo diferente de `parametros_invalidos` ou espera esgotada), a interface SHALL usar dados simulados fixos (efic 1.8, stress 45, prod 8.5 e 20 pontos de crescimento lineares), exibir métricas, gráfico e score, calibrar a fazenda e mostrar o selo "Dados de demonstração" até a próxima simulação real. Esses dados MUST NOT alterar melhor score nem conquistas.

#### Scenario: API indisponível
- **WHEN** o gateway está fora do ar, ou a página foi aberta pelo proxy local da porta 8001, e o usuário roda a simulação
- **THEN** depois das novas tentativas, métricas, gráfico e score são exibidos a partir dos dados simulados junto ao selo "Dados de demonstração"

#### Scenario: Progresso preservado
- **WHEN** o melhor score é 70 e a simulação cai nos dados de demonstração (score 97)
- **THEN** o melhor score continua 70 e nenhuma conquista é desbloqueada

#### Scenario: Erro de validação sem demonstração
- **WHEN** o envio recebe 400 ou a simulação falha com motivo `parametros_invalidos`
- **THEN** os dados de demonstração não são usados e o selo "Dados de demonstração" fica oculto

### Requirement: Mensagem final de status
Ao concluir, a mensagem de status SHALL combinar, nesta ordem e separados por " | ", o aviso de demonstração (quando houver), as dicas de melhoria (quando houver) e o resumo da temporada calibrada; sem dicas nem aviso, exibe "Simulação concluída com sucesso." seguido do resumo. O aviso de demonstração é "Usando dados simulados (API indisponível)" em falha de comunicação com o gateway e "<mensagem do motivo> Usando dados simulados." quando a simulação falhou ou a espera esgotou.

#### Scenario: Página completa
- **WHEN** uma simulação real sem dicas termina na página principal
- **THEN** o status exibe "Simulação concluída com sucesso. | Temporada: crescimento X%/dia, drenagem Y/dia, rendimento xZ."

#### Scenario: Resultado real com dicas
- **WHEN** uma simulação real retorna efic 1.2
- **THEN** o status contém "Dicas: Baixa eficiência: tente outra região." e também "Temporada: crescimento X%/dia, drenagem Y/dia, rendimento xZ."

#### Scenario: Demonstração
- **WHEN** o envio do pedido falha em todas as tentativas
- **THEN** o status começa com "Usando dados simulados (API indisponível)" em estilo de aviso

#### Scenario: Demonstração após falha da simulação
- **WHEN** a simulação falha com motivo `clima_indisponivel`
- **THEN** o status começa com "Dados climáticos indisponíveis para esse período. Usando dados simulados." em estilo de aviso

## ADDED Requirements

### Requirement: Progresso da simulação assíncrona
Do clique em simular até o resultado, a falha ou o erro, a interface SHALL manter o botão de simular desabilitado e mostrar, numa região anunciada a leitores de tela (`aria-live="polite"`, `role="status"`), "Na fila..." ao receber o 202 (`recebida`), "Buscando clima..." para `clima_solicitado` e "Simulando..." para `simulando`. Um estado que não avança em relação ao já exibido MUST ser ignorado.

#### Scenario: Etapas visíveis
- **WHEN** o gateway aceita o pedido e emite os estados `clima_solicitado` e `simulando`
- **THEN** o status exibe "Na fila...", "Buscando clima..." e "Simulando..." nessa ordem e o botão fica desabilitado

#### Scenario: Conclusão
- **WHEN** chega o evento `completed`
- **THEN** a conexão de eventos é fechada, o botão é reabilitado e os resultados são exibidos pelo mesmo fluxo de exibição, score e conquistas de hoje

#### Scenario: Conexão de eventos cai
- **WHEN** a conexão de eventos cai no meio da simulação e o navegador reconecta
- **THEN** a interface continua do estado em que estava, sem repetir nem regredir mensagens

#### Scenario: Conexão de eventos recusada
- **WHEN** a conexão de eventos é recusada antes do evento final (por exemplo, 502 da borda com o gateway reiniciando)
- **THEN** a interface reabre a conexão a cada 3 s, sem enviar outro pedido, até receber o evento final ou atingir o limite de espera de 200 s

### Requirement: Falha da simulação assíncrona
Ao receber `failed`, a interface SHALL fechar a conexão de eventos, reabilitar o botão e exibir a mensagem do motivo: `parametros_invalidos` → o `error` recebido; `clima_indisponivel` → "Dados climáticos indisponíveis para esse período."; `tempo_esgotado` → "A simulação demorou demais. Tente novamente."; `erro_interno` ou motivo desconhecido → "Erro no servidor. Tente novamente.". Sem evento final em 200 s após o 202, a interface SHALL tratar a espera como `tempo_esgotado`.

#### Scenario: Parâmetros inválidos
- **WHEN** a simulação falha com motivo `parametros_invalidos`
- **THEN** o texto de `error` recebido é exibido em estilo de erro, os dados de demonstração não são usados e o progresso não muda

#### Scenario: Clima indisponível
- **WHEN** a simulação falha com motivo `clima_indisponivel`
- **THEN** a interface aplica a regra de dados de demonstração com o aviso "Dados climáticos indisponíveis para esse período. Usando dados simulados."

#### Scenario: Motivo desconhecido
- **WHEN** a simulação falha com um motivo fora da lista
- **THEN** a interface trata como `erro_interno` e o aviso começa com "Erro no servidor. Tente novamente."

#### Scenario: Sem resposta em 200 s
- **WHEN** nenhum evento final chega em 200 s após o 202
- **THEN** a interface fecha a conexão de eventos, trata como `tempo_esgotado` e aplica a regra de dados de demonstração com o aviso "A simulação demorou demais. Tente novamente. Usando dados simulados."
