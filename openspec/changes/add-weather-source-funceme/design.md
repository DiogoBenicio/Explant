# Design

## Context

Ver proposal.md — Why. A referência é `FuncemeAdapter.js` da stratolit: `https://api1.funceme.br/rpc`, com descoberta em `v3/dado-sensor?sensor=&instituicao=&intervalo=1h&periodo=24h` (instituições 1 FUNCEME, 41 INMET, 190 CIIAGRO, 116 INEMA-BA) e série em `v1/dado-sensor-grafico?estacao=&sensor=&periodo=6h`.

## Goals / Non-Goals

**Goals:** cobertura do Ceará e vizinhos sem duplicar o INMET quando a fonte INMET estiver ativa.

**Non-Goals:** rede de voluntários (dados diários).

## Decisions

1. **Descoberta** de 8 chamadas por ciclo (4 instituições × 2 sensores), que entram no orçamento.
2. **Série** a 1 req/s com cursor e orçamento no estado da fonte (mesmo mecanismo da ANA, extraído para o núcleo se a ANA já estiver arquivada).
3. **Duplicata com o INMET**: o padrão é não ignorar nada, porque a fonte INMET exige token que pode não existir. Com o INMET ativo, o usuário define `FUNCEME_SKIP_INSTITUICOES=INMET`. A equivalência por distância (change INMET) cobre o resto.
4. **Contrato** validado com o mecanismo `ContratoQuebrado` (change SIBH).

## Risks / Trade-offs

- [API RPC muda sem aviso] → validação de contrato e saúde `falha`.
- [Duplicata INMET quando o usuário esquece a variável] → equivalência por distância e nome.
