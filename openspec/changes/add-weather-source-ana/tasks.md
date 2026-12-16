# Tasks

> **Dono de arquivo na Fase 1 (worktree).** Pré-requisito: `extend-weather-core-sources` mergeada em `develop`.
> - **Pode tocar:** `services/explant-weather-worker/app/fontes/ana.py`, `tests/test_ana*.py`, `tests/fixtures/ana*`, o bloco sob `# --- ANA` no `docker-compose.yml` e esta pasta.
> - **Não toca:** `registro.py`, `agendador.py`, `http.py`, `fontes/base.py`, `persistencia.py`, `tests/conftest.py`, `requirements.txt`, `explant-shared/`, `.env.example`, `README.md`, `openspec/roadmap.md`, `.claude/`, `CLAUDE.md`.
> - Faltou algo no núcleo: pare e registre em Lacunas de contexto.
> - Não suba o compose no worktree (nomes e portas fixos).

## 1. Fonte ANA (Fase 1)

- [x] 1.1 [backend] Adaptador ANA em `app/fontes/ana.py` com `DEFINICAO` (sem `credenciais`): catálogo e dados com XML lido por `defusedxml`, hora local → UTC, portando a lógica de `AnaAdapter.js`/`anaTransformer.js` da stratolit, com fixtures XML reais. Medir o tamanho de `ListaEstacoesTelemetricas` e, acima de 5 MB, declarar `max_bytes`. Verificar com testes dos cenários "Estação com chuva e nível", "Resposta sem dados" e "Leitura de 20 h atrás"
- [x] 1.2 [backend] Varredura com `ctx.cursor` (índice, `vazio_desde`, `pular_ate`, catálogo de reserva), `coletar_por_item` sob `ctx.prazo` e `ctx.degradado`; verificar com testes dos cenários "Orçamento esgotado", "Estação com erro na varredura", "Estação desativada de fato", "Catálogo indisponível" e "Sem catálogo de reserva"
- [x] 1.3 [backend] Compose: `ANA_ENABLED`, `ANA_CRON`, `ANA_RATE_POR_S`, `ANA_ORCAMENTO_S` e `ANA_JANELA_HORAS` sob `# --- ANA` (sem `ANA_HIDROWEB_*`); verificar com `docker compose config` mostrando as cinco variáveis

## 2. Integração (Fase 2, após o merge, na sessão principal)

- [ ] 2.1 [testes] Fase 2 (após o merge, na sessão principal): registrar aqui o resultado da verificação integrada única (~3 h, cinco fontes, `develop`) para a ANA: estações da ANA no `explant-database`, zero 429 do host da ANA e nenhuma `coleta_execucao` da ANA acima de 540 s
- [x] 2.2 [docs] Fase 2 (após o merge, na sessão principal): README, linha da ANA nas fontes (acesso, cadência, variáveis, `ANA_ORCAMENTO_S`/`ANA_JANELA_HORAS`); verificar contra o `.env.example`
- [x] 2.3 [docs] Fase 2 (após o merge, na sessão principal): `openspec/roadmap.md`, status da 4a

## 3. Atualizar micro skills

- [x] 3.1 [docs] Fase 2 (após o merge, na sessão principal): knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas (bloco curto da ANA na `kb-weather-sources`, mantendo ≤ 40 linhas); verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
- Fase 1: catálogo de 4,05 MB (5.231 estações), 22% abaixo do teto de 5 MB; se crescer, declarar `max_bytes` de 8 MB. `DataHora` em horário de Brasília para o país todo; instante é o fim do intervalo.
- Fase 1: a latência é o gargalo (estações vazias levam de 0,2 a 15 s, mediana ~2 s). Um ciclo completo pode passar de 24 h nos primeiros 15 dias. Decidir na 2.1: janela maior, limiar de parada menor ou varredura concorrente.
- Fase 1: sem circuito de conectividade por execução (a stratolit abortava após 8 falhas seguidas). Com a ANA fora, o cursor avança sem ler, como pede a spec.
- Fase 1: `estacoes()` devolve as 5.231 estações a cada execução (um upsert por estação); medir na 2.1 se cabe nos 60 s de reserva.
- Fase 1: nível sem faixa no núcleo (ex.: 02349083 com -3498). O SIBH descarta fora de [-500, 5000] cm no adaptador; avaliar uma faixa única no núcleo.
