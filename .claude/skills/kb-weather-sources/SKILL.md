---
name: kb-weather-sources
description: Fontes de clima do explant-weather-worker (6 fontes): como adicionar uma fonte, pipeline do núcleo, regras de normalização e persistência, armadilhas. Carregue em tarefa em services/explant-weather-worker.
---

# Fontes de clima (weather-worker)

Fontes: `services/explant-weather-worker/app/**`, `alembic/versions/`, `tests/`, changes `add-weather-ingestion-alerta-rio`, `extend-weather-core-sources` e `add-weather-source-*`. Mensageria em `kb-messaging`, compose/.env em `kb-services`.

## Adicionar uma fonte
- Um módulo em `app/fontes/` que exporta `DEFINICAO = Definicao(id, nome, prefixo, cron_padrao, construir, credenciais, max_bytes, orcamento_padrao_s, janela_horas_padrao)` (`fontes/base.py`); `registro.py` varre por `pkgutil`. Na partida: id ou prefixo repetido (`ValueError`) e `DEFINICAO` de tipo errado (`TypeError`) falham; módulo sem `DEFINICAO` (ex.: `base`) é ignorado com log.
- `construir(ctx)` recebe o MESMO `Contexto` que o executor relê ao fim (sem cópia) e devolve um `Fonte` (Protocol: `id`, `requer_credencial`, `estacoes()`, `coletar(janela)`).
- `Contexto`: `obter(url, headers)` (GET), `enviar` (POST sem cache; retentado em 429/5xx como o GET), `env`, `cursor` (jsonb em `clima.fonte_estado`, ≤ 1 MB; gravado em sucesso ou erro da coleta, mantido se a gravação das leituras falha), `memoria` (processo, nunca banco), `prazo` (base `loop.time()`, = orçamento − 60 s), `degradado`, `fonte` (só rótulo de log).
- `coletar_por_item(itens, fn, ctx)`: respeita o prazo (não degrada sozinho); `ErroFonte` por item é logado e contado (todos falham = erro; alguns = `ctx.degradado`); `ErroAutenticacao`, `ContratoQuebrado` e `CorpoGrande` propagam. O executor NÃO impõe o prazo a quem não usa `coletar_por_item`/`timeout_at`.
- Env por fonte: `<PREFIXO>_ENABLED|_CRON|_RATE_POR_S|_JANELA_HORAS` (1..8760)`|_ORCAMENTO_S` (61..86400); inválido falha na partida (`ValueError`); sem env vale o padrão da `Definicao`, com as mesmas regras. `max_bytes` por fonte 1..50 MB (padrão 5 MB). Registro guarda só se a credencial existe, nunca o valor.
- Adaptador devolve `EstacaoBruta`/`LeituraBruta` (unidades canônicas, UTC aware); nunca toca banco nem broker. Erros: `ErroFonte`, `ErroAutenticacao`, `ContratoQuebrado`, `CorpoGrande` (`base.py`).

## Pipeline do núcleo
- `agendador.py` (`Executor.executar`): coletar -> `normalizar` (`normalizacao.py`) -> `gravar_coleta(sm, fonte, estacoes, leituras, agora, correlation_id)` (`persistencia.py`, uma transação: brutas em `clima.leitura_bruta_aux` + recálculo + upsert + estação nova/alterada + outbox `clima`) -> saúde (`saude.py`, outbox a cada execução). Um job APScheduler por fonte; 1ª coleta na partida.
- Filtro de janela no núcleo; reaper e trava de 5 min na partida; limites 0 falham na partida.

## Regras que pegam desprevenido
- Hora da leitura = `floor(t - 1 s)` (`hora_da_leitura`), feita no núcleo; o adaptador devolve o instante bruto. `acumulado_60min=True` = a origem já entrega o acumulado móvel, não somar.
- Sentinelas `-9999`, `-999`, `9999` (sem `999`, pressão plausível) viram nulo sem suspeita; fora da faixa vira `qualidade='suspeita'`. Faixas em `FAIXAS` (direção do vento 0-360 é acréscimo nosso). Valores arredondados a 4 casas antes do hash.
- Hash = variáveis + `qualidade` + `completa` (`hash_observacao`); upsert só se mudou. Brutas têm chave única (fonte, codigo, instante, chave de leitura); recalcula as horas afetadas (`aux_horas()`) e as provisórias vencidas; publica só o que mudou de hash, em lotes `lote_evento()` (`LOTE_MAXIMO`=500). `publicadas` conta observações, não eventos.
- `clima.observacao` particionada por mês (`clima.observacao_pAAAAMM`), sem partição DEFAULT: hora sem partição falha (`clima.criar_particao(date)`, `criar_particoes_antecipadas`). Sem FKs; DDL plpgsql via `exec_driver_sql`.
- Circuit breaker: execução degradada conta como sucesso; conta execuções com erro, não requisições (`WEATHER_CB_LIMITE`=5, `WEATHER_CB_PAUSA_MIN`=15); a pausa persiste em `clima` e sobrevive a reinício.
- 401/403 vira `ErroAutenticacao` sem retentativa (`http.py`); demais erros usam `tenacity`; `Retry-After` bloqueia o host.
- `estacoes()` e `coletar()` partilham a resposta (1 requisição por coleta, `_ObterExecucao`).
- `ClienteHttp`: teto `max_bytes`, prazo total 90 s, limitador por host compartilhado (autouse `reiniciar_limites()`).
- Credencial nunca vai a log nem outbox; `http.py` põe `httpx`/`httpcore` em WARNING (token na URL do INMET).

## Fontes (fontes/*.py; env em `kb-services`)
- Alerta Rio: "T" na hora, ausente = `"None"`; BRT -> UTC; `defusedxml`; ano fora de 2000-2100 descartado.
- SIBH (API sem doc): nível já em cm, descarta fora de [-500, 5000] (acima é cota absoluta); `SIBH_SKIP_OWNERS`; dono real é `SP ÁGUAS`, não DAEE.
- ANA: `DataHora` em Brasília, instante = fim do intervalo; catálogo 4 MB (5.231 estações, teto 5 MB; se crescer `max_bytes` 8 MB); varredura rotativa (`cursor["indice"]`), reserva de 7 dias; latência 0,2-15 s por estação vazia (gargalo, ciclo pode passar de 24 h); `ANA_JANELA_HORAS`=24; sem faixa de nível no núcleo.
- CEMADEN: token do SGAA em `ctx.memoria`; sensores 10/60/90 = chuva/temp/umidade; rodízio de UF em `cursor["ultima"]`. Hipótese: `timeToExp`, fuso de `datahora` e histórico de 6 h não confirmados (sem credencial).
- INMET: opção por estação (rodízio `cursor["ultima"]`), token no caminho da URL; ~600 estações a 1 req/s pedem `INMET_ORCAMENTO_S`=540 (2 execuções). Hipótese: `HR_MEDICAO` HHMM UTC e `RAD_GLO` em kJ/m².
- FUNCEME: 1 chamada por estação com os 4 sensores (2/6/14/22); descoberta 4 instituições x 4 sensores, reserva 7 dias em `cursor["catalogo"]`, `FUNCEME_SKIP_INSTITUICOES`; rótulo UTC, fim vs início do intervalo não provado.
- Equivalência (`persistencia.py`): estação nova a ≤ 200 m de outra fonte com mesmo nome normalizado grava `metadados.equivalente_a`.
- `pydantic` vem de `explant-shared`, não do `requirements.txt` do worker.

## Testes
- `cd services/explant-weather-worker && pytest`; banco com `TESTE_WEATHER_PG_DSN` (sem ele, pulam). Projector: `TESTE_PG_GATEWAY_DSN`/`TESTE_PG_CLIMATE_DSN`. HTTP com `respx`/`httpx.MockTransport` (`respx` só no stage `teste`); fixtures reais em `tests/fixtures/alertario.xml` (33 estações, 2026-12-14) e `alertario_minimo.xml`.
