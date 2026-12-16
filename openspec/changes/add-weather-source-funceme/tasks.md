# Tasks

> **Dono de arquivo na Fase 1 (worktree).** Pré-requisito: `extend-weather-core-sources` mergeada em `develop`.
> - **Pode tocar:** `services/explant-weather-worker/app/fontes/funceme.py`, `tests/test_funceme*.py`, `tests/fixtures/funceme*`, o bloco sob `# --- FUNCEME` no `docker-compose.yml`, o bloco FUNCEME do `.env.example` (só se a 1.2 criar `FUNCEME_JANELA_HORAS`) e esta pasta.
> - **Não toca:** `registro.py`, `agendador.py`, `http.py`, `fontes/base.py`, `persistencia.py`, `tests/conftest.py`, `requirements.txt`, `explant-shared/`, `README.md`, `openspec/roadmap.md`, `.claude/`, `CLAUDE.md`.
> - Faltou algo no núcleo: pare e registre em Lacunas de contexto.
> - Não suba o compose no worktree (nomes e portas fixos).

## 1. Fonte FUNCEME (Fase 1)

- [x] 1.1 [backend] Adaptador FUNCEME em `app/fontes/funceme.py` com `DEFINICAO`: descoberta (4 instituições × 4 sensores), mapa nome → id das instituições ignoradas, `metadados.instituicao`, fuso da origem → UTC, modelos pydantic estritos → `ContratoQuebrado`, portando a lógica de `FuncemeAdapter.js`/`funcemeTransformer.js` da stratolit, com fixtures reais; verificar com testes dos cenários "Estação de instituição ignorada", "Estação própria" e "Resposta da FUNCEME fora do formato"
- [x] 1.2 [backend] Varredura com `ctx.cursor` (índice e catálogo de reserva de 7 dias), `coletar_por_item` sob `ctx.prazo` e `ctx.degradado`; estimar o ciclo (estações × 4 chamadas) e, se passar de 6 h, definir `FUNCEME_JANELA_HORAS` e `periodo` coerentes; verificar com testes dos cenários "Orçamento da FUNCEME esgotado", "Estação da FUNCEME com erro", "Descoberta indisponível" e "Sem reserva da FUNCEME"
- [x] 1.3 [backend] Compose: `FUNCEME_ENABLED`, `FUNCEME_CRON`, `FUNCEME_RATE_POR_S`, `FUNCEME_ORCAMENTO_S` e `FUNCEME_SKIP_INSTITUICOES` (e `FUNCEME_JANELA_HORAS`, se a 1.2 criar) sob `# --- FUNCEME`; verificar com `docker compose config`

## 2. Integração (Fase 2, após o merge, na sessão principal)

- [ ] 2.1 [testes] Fase 2 (após o merge, na sessão principal): registrar aqui o resultado da verificação integrada única (~3 h, cinco fontes, `develop`) para a FUNCEME: estações das instituições não ignoradas projetadas, nenhuma `coleta_execucao` da FUNCEME acima de 540 s e zero 429 do host da FUNCEME
- [x] 2.2 [docs] Fase 2 (após o merge, na sessão principal): README, linha da FUNCEME nas fontes, com a orientação de `FUNCEME_SKIP_INSTITUICOES=INMET` quando o INMET estiver ativo; verificar contra o `.env.example`
- [x] 2.3 [docs] Fase 2 (após o merge, na sessão principal): `openspec/roadmap.md`, status da 4e

## 3. Atualizar micro skills

- [x] 3.1 [docs] Fase 2 (após o merge, na sessão principal): knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas (bloco curto da FUNCEME na `kb-weather-sources`, mantendo ≤ 40 linhas); verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
- Fase 1: rótulos de tempo em UTC confirmados; não provado se marcam o fim ou o início do intervalo (mantido "fim"). Conferir na verificação integrada.
