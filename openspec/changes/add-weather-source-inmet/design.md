# Design

## Context

Ver proposal.md — Why. A stratolit não coleta observações do INMET (só previsão), então não há referência de código. A API de estações do INMET é conhecida, mas exige token solicitado ao órgão. O endpoint da parceria INMET/Alerta Rio não foi identificado.

## Goals / Non-Goals

**Goals:** INMET completo; parceria investigada com resultado registrado.

**Non-Goals:** deduplicar nas rotas de consulta.

## Decisions

1. **API de estações**: catálogo em `https://apitempo.inmet.gov.br/estacoes/T` (automáticas) e dados em `https://apitempo.inmet.gov.br/token/estacao/{data_ini}/{data_fim}/{codigo}/{token}` (datas `YYYY-MM-DD`), uma chamada por estação e por janela, a 1 req/s. Cerca de 600 chamadas por ciclo: com cadência horária e 1 req/s, o ciclo cabe em ~10 min. O formato da URL é ⚠️ a confirmar com o token em mãos (tarefa 1.1).
2. **Token na URL**: é exigência da API. O núcleo HTTP mascara o segmento do token em logs e erros (mesmo filtro da change CEMADEN, generalizado aqui se ainda não existir).
3. **Parceria como investigação com prazo** (tarefa 1.1): procurar o endpoint no portal e no mapa do INMET (camadas de estações parceiras). Se não houver acesso estável e público ou autorizado, a fonte fica desabilitada e a lacuna é registrada. Isso não muda a spec: o requisito já cobre o caso desabilitado.
4. **Equivalência** calculada no worker ao descobrir a estação (distância haversine ≤ 200 m + nome normalizado), aplicável a qualquer par de fontes. As próximas fontes (SIBH, FUNCEME) reutilizam a mesma regra.

## Risks / Trade-offs

- [Token negado ou demorado] → fonte em `sem_credencial`; nada mais é bloqueado.
- [URL da API diferente do esperado] → tarefa 1.1 confirma antes do adaptador.
- [Falso positivo de equivalência] → exige distância e nome; caso registrado em log para revisão.
