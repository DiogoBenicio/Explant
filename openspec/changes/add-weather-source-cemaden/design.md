# Design

## Context

Ver proposal.md — Why. Usa o núcleo de coleta da change 2. A referência é `CemadenAdapter.js` da stratolit (token no SGAA, dados na PED, rede 11 = pluviômetros).

## Goals / Non-Goals

**Goals:** renovação de token sem tempestade de pedidos e sem vazar segredo.

**Non-Goals:** outras redes do CEMADEN.

## Decisions

1. **Token**: `POST https://sgaa.cemaden.gov.br/SGAA/rest/controle-token/tokens` com e-mail e senha. O token e a expiração ficam **só em memória** no worker; num reinício ele pede um novo. Alternativa descartada: guardar no banco, que espalha segredo e não vale a pena pelo custo de um pedido no reinício.
2. **Exclusão mútua** com `asyncio.Lock` em volta da obtenção do token.
3. **Dados**: `GET https://sws.cemaden.gov.br/PED/rest/pcds/pcds-dados-recentes?rede=11&uf=<UF>` com o token no cabeçalho, uma chamada por UF, `CEMADEN_RATE_POR_S` padrão 5.
4. **Sanitização**: os erros do httpx são convertidos para mensagens sem corpo nem cabeçalhos antes de chegar ao log (filtro no logger que mascara `token`, `password` e `email`).

## Risks / Trade-offs

- [PED muda o contrato] → saúde `falha` e teste com fixture real.
- [Limite real da PED desconhecido] → padrão conservador de 5 req/s; respeito a `Retry-After`.
