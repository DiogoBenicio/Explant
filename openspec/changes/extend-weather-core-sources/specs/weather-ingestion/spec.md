# Spec Delta

## MODIFIED Requirements

### Requirement: Janela sobreposta e idempotência
Cada coleta SHALL reler as últimas `<FONTE>_JANELA_HORAS` horas da fonte (vazio = padrão declarado pela fonte, senão `WEATHER_JANELA_HORAS`, padrão 6), descartar leituras com fim fora de [agora − janela, agora + 10 min] e gravar por upsert em (fonte, estação, hora). Repetir uma coleta não duplica linhas; dado atrasado preenche a hora que faltava. Janela inválida impede a partida do worker.

#### Scenario: Coleta repetida
- **WHEN** a mesma coleta roda duas vezes seguidas
- **THEN** o número de observações gravadas não muda

#### Scenario: Dado atrasado
- **WHEN** a origem publica com 2 h de atraso a chuva de uma hora que estava sem dado
- **THEN** a próxima coleta preenche aquela hora

#### Scenario: Dado fora da janela
- **WHEN** a origem informa uma leitura de meses atrás ou com fim mais de 10 min no futuro
- **THEN** a leitura é descartada e nenhuma partição é criada por causa dela

#### Scenario: Janela própria da fonte
- **WHEN** `ANA_JANELA_HORAS=24`, `WEATHER_JANELA_HORAS=6` e a ANA informa uma leitura de 20 h atrás
- **THEN** a leitura é gravada, e a mesma leitura vinda de uma fonte sem janela própria seria descartada

#### Scenario: Janela padrão da fonte
- **WHEN** a ANA declara janela padrão de 24 h, `ANA_JANELA_HORAS` está ausente e `WEATHER_JANELA_HORAS=6`
- **THEN** a ANA relê 24 h; com `ANA_JANELA_HORAS=12` a janela passa a 12 h e as demais fontes seguem em 6 h

#### Scenario: Janela inválida
- **WHEN** `ANA_JANELA_HORAS=0` ou `ANA_JANELA_HORAS=8761`
- **THEN** o worker não parte e o erro nomeia a variável

#### Scenario: Janela padrão declarada inválida
- **WHEN** a fonte declara janela padrão negativa, não numérica ou acima de 8760 (1 ano) e `ANA_JANELA_HORAS` está ausente
- **THEN** o worker não parte, pelas mesmas regras da janela por fonte

#### Scenario: Janela de 1 ano no limite
- **WHEN** `ANA_JANELA_HORAS=8760`
- **THEN** a janela é aceita (o limite é inclusivo)

### Requirement: Saúde da fonte
Cada execução de coleta SHALL registrar início, fim, requisições, observações gravadas e erros. Ao terminar, publica `weather.source.health` com status `ok`, `degradada`, `falha` ou `sem_credencial` (`desabilitada` só na partida de fonte desligada) e o instante do último sucesso. O motivo de uma execução com erro ou degradada fica em `clima.coleta_execucao.erro` e no log, nunca no evento de saúde, e nunca contém credencial.

#### Scenario: Execução bem-sucedida
- **WHEN** uma coleta termina sem erro
- **THEN** a saúde da fonte é `ok` com o último sucesso atualizado

#### Scenario: Execução degradada pela fonte
- **WHEN** uma coleta termina sem erro, mas a fonte sinalizou degradação (dado parcial ou catálogo de reserva)
- **THEN** a saúde da fonte é `degradada`, o último sucesso é atualizado e o motivo fica em `clima.coleta_execucao.erro`

#### Scenario: Motivo de falha registrado
- **WHEN** uma coleta termina com erro de autenticação
- **THEN** a saúde é `falha`, `clima.coleta_execucao.erro` traz o tipo do erro e o host, e o log `falha_autenticacao` não contém a credencial

## ADDED Requirements

### Requirement: Registro de fontes por módulo
Cada fonte SHALL ser declarada no seu próprio módulo de fonte do worker e encontrada na partida, sem lista central a editar. Dois módulos com o mesmo id de fonte, ou um módulo de fonte que falha ao carregar, impedem a partida.

#### Scenario: Fonte nova sem tocar o núcleo
- **WHEN** um módulo de fonte novo declara a fonte `teste` com o seu cron padrão
- **THEN** a fonte `teste` é agendada junto com o Alerta Rio, sem alteração em outro arquivo

#### Scenario: Id repetido
- **WHEN** dois módulos declaram a fonte `alertario`
- **THEN** o worker não parte e o erro nomeia o id repetido

### Requirement: Estado da fonte entre execuções
O worker SHALL guardar, por fonte, um estado de progresso (cursor) no banco do clima, entregá-lo à fonte no início de cada execução e gravar a versão atualizada ao fim, inclusive quando a coleta termina em erro. Se a gravação das leituras falhar, o estado anterior é mantido. Uma memória por fonte que dura enquanto o processo roda (para token temporário) nunca é gravada no banco. Estado de progresso acima de 1 MB serializado é erro da execução.

#### Scenario: Cursor preservado após erro
- **WHEN** a fonte avança o cursor da estação 100 para a 140 e a execução termina em erro na estação 141
- **THEN** a execução seguinte recebe o cursor na estação 140

#### Scenario: Falha ao gravar não avança o cursor
- **WHEN** a fonte avança o cursor da estação 100 para a 140 e a gravação das leituras falha
- **THEN** a execução termina com erro e a execução seguinte recebe o cursor na estação 100

#### Scenario: Memória fora do banco
- **WHEN** uma fonte guarda um token na memória do processo e o worker reinicia
- **THEN** o token não existe em nenhuma tabela do banco do clima, e a fonte começa sem ele

#### Scenario: Estado grande demais
- **WHEN** a fonte tenta gravar um estado de 2 MB
- **THEN** a execução termina com erro e o estado anterior é mantido

### Requirement: Orçamento de tempo por fonte
Com `<FONTE>_ORCAMENTO_S` definido (ou, na ausência dele, o orçamento padrão declarado pela fonte), a fase de coleta de cada execução SHALL terminar até 60 s antes do orçamento, cancelando a requisição em andamento no prazo e gravando o que já foi lido. A execução inteira (coleta + gravação) termina em até esse orçamento. A variável de ambiente sobrescreve o padrão da fonte; valor inválido (variável ou padrão) impede a partida.

#### Scenario: Orçamento esgotado com dados parciais
- **WHEN** `ANA_ORCAMENTO_S=540` e a origem responde devagar
- **THEN** a coleta para em até 480 s, as leituras obtidas até ali são gravadas e a execução termina em até 540 s

#### Scenario: Orçamento padrão da fonte
- **WHEN** a ANA declara orçamento padrão de 540 s e `ANA_ORCAMENTO_S` está ausente
- **THEN** a ANA coleta com orçamento de 540 s; com `ANA_ORCAMENTO_S=300` vale 300 s, e uma fonte sem padrão nem variável segue sem prazo

#### Scenario: Orçamento padrão inválido
- **WHEN** a `Definicao` de uma fonte declara orçamento padrão de 45 s (até 60 s, a reserva da gravação) ou de 86401 s (acima de 1 dia), ou janela padrão de 8761 h
- **THEN** o worker não parte e o erro nomeia a fonte e o campo

#### Scenario: Orçamento inválido
- **WHEN** `FUNCEME_ORCAMENTO_S=0` ou `FUNCEME_ORCAMENTO_S=86401`
- **THEN** o worker não parte e o erro nomeia a variável

#### Scenario: Orçamento menor que a reserva
- **WHEN** `ANA_ORCAMENTO_S=45`
- **THEN** o worker não parte e o erro nomeia a variável

### Requirement: Requisições com cabeçalho e POST
O worker SHALL permitir que uma fonte envie cabeçalhos e requisições POST pelo mesmo limite por host, retentativas e tratamento de 401/403 do GET. Uma requisição POST nunca é reaproveitada de uma resposta anterior. Cabeçalhos, corpo, query string e URL completa nunca aparecem em log, evento ou erro registrado.

#### Scenario: Token por POST
- **WHEN** uma fonte faz POST de login seguido de GET com o token no cabeçalho, duas vezes na mesma execução
- **THEN** são feitas duas requisições POST, e o log tem só host, status e duração de cada uma

#### Scenario: POST recusado
- **WHEN** o POST de login recebe 401
- **THEN** não há retentativa, e a execução registra erro de autenticação sem o corpo enviado

### Requirement: Erro por item da fonte
Quando uma fonte coleta item a item (estação ou lote), uma falha da origem num item SHALL ser registrada e pulada, e a execução segue com os demais e termina `degradada`. Se todos os itens tentados falharem, a execução termina com erro. Erro de autenticação, de contrato quebrado ou de resposta acima do teto num item encerra a execução com erro imediatamente. Esgotar o orçamento no meio da varredura não é falha de item nem degradação.

#### Scenario: Uma estação com erro
- **WHEN** 1 de 50 estações responde HTTP 404
- **THEN** as outras 49 são gravadas e a saúde da fonte é `degradada`, com 1 item com falha no motivo

#### Scenario: Todas as estações com erro
- **WHEN** todas as estações tentadas respondem HTTP 500 após as retentativas
- **THEN** a execução termina com erro e conta no circuit breaker

#### Scenario: Orçamento esgotado sem falha de item
- **WHEN** o orçamento acaba depois de 30 de 50 estações, todas sem erro
- **THEN** as 30 são gravadas e a saúde da fonte é `ok`

#### Scenario: Causa da falha de item registrada
- **WHEN** 1 de 50 estações responde HTTP 404
- **THEN** o log traz a falha com o motivo (só host e status) e o motivo da degradação inclui essa última causa

#### Scenario: Resposta acima do teto no meio
- **WHEN** a 3ª estação responde mais que o teto da fonte
- **THEN** a execução termina com erro de corpo grande, sem tentar as seguintes e sem virar degradação

#### Scenario: Credencial recusada no meio
- **WHEN** a 3ª estação responde 401
- **THEN** a execução termina com erro de autenticação sem tentar as seguintes

### Requirement: Teto de resposta por fonte
Cada resposta de uma origem SHALL ter no máximo o teto declarado pela fonte (padrão 5 MB, máximo 50 MB). Acima dele, a resposta é abandonada sem ser lida até o fim e sem retentativa, e a execução registra o erro.

#### Scenario: Resposta acima do padrão
- **WHEN** uma fonte sem teto próprio recebe uma resposta de 6 MB
- **THEN** a leitura é interrompida e a execução registra erro de corpo grande, sem retentativa

#### Scenario: Teto próprio da fonte
- **WHEN** uma fonte declara teto de 20 MB e recebe uma resposta de 8 MB
- **THEN** a resposta é processada normalmente
