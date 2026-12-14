# Design

## Context

Ver proposal.md — Why. Usa o núcleo de coleta de `add-weather-ingestion-alerta-rio` (interface `Fonte`, HTTP limitado, estado persistente). A referência é `AnaAdapter.js` da stratolit.

## Goals / Non-Goals

**Goals:** cobrir todo o catálogo telemétrico em ciclos sem exceder 1 req/s.

**Non-Goals:** HidroWebService REST (preparado só nas variáveis).

## Decisions

1. **Serviço SOAP/HTTP-GET legado** `https://telemetriaws1.ana.gov.br/ServiceANA.asmx`: `ListaEstacoesTelemetricas?statusEstacoes=0&origem=0` para o catálogo e `DadosHidrometeorologicos?codEstacao=&dataInicio=&dataFim=` (dd/MM/yyyy) para os dados, com XML parseado por `defusedxml`. Alternativa: HidroWebService REST, mais moderno, mas exige cadastro. Fica como plano B se o legado for desligado.
2. **Cursor e orçamento** em `clima.fonte_estado` (cursor = índice no catálogo ordenado por código). Com 1 req/s e 540 s, são cerca de 500 estações por execução; o ciclo completo leva algumas horas, e isso é aceito porque a janela sobreposta é ampliada para a ANA (`ANA_JANELA_HORAS`, padrão 24, em vez dos 6 h gerais de `WEATHER_JANELA_HORAS`).
3. **Pular estação parada** com marca `vazio_desde` por estação no estado da fonte.
4. **Catálogo de reserva** gravado em `clima.fonte_estado.metadados` com data.

## Risks / Trade-offs

- [Serviço legado desligado sem aviso] → saúde `falha` e alarme no log; plano B HidroWeb com as variáveis já reservadas.
- [Ciclo de várias horas atrasa estações do fim da lista] → janela de 24 h na ANA e ordem rotativa.
