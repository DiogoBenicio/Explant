# Tasks

> **Dono de arquivo na Fase 1 (worktree).** Pré-requisito: `extend-weather-core-sources` mergeada em `develop`.
> - **Pode tocar:** `services/explant-weather-worker/app/fontes/sibh.py`, `tests/test_sibh*.py`, `tests/fixtures/sibh*`, o bloco sob `# --- SIBH` no `docker-compose.yml` e esta pasta.
> - **Não toca:** `registro.py`, `agendador.py`, `http.py`, `fontes/base.py` (o `ContratoQuebrado` já existe), `persistencia.py`, `tests/conftest.py`, `requirements.txt`, `explant-shared/`, `.env.example`, `README.md`, `openspec/roadmap.md`, `.claude/`, `CLAUDE.md`.
> - Faltou algo no núcleo: pare e registre em Lacunas de contexto.
> - Não suba o compose no worktree (nomes e portas fixos).

## 1. Fonte SIBH (Fase 1)

- [x] 1.1 [backend] Modelos pydantic estritos do SIBH em `app/fontes/sibh.py`; `ValidationError` ou JSON inválido → `ContratoQuebrado` (sem helper no núcleo); verificar com o teste do cenário "Campo renomeado pela origem" (nada gravado, `coleta_execucao.erro` com `ContratoQuebrado`)
- [x] 1.2 [backend] Adaptador SIBH com `DEFINICAO` (catálogo, lotes de 10 com `coletar_por_item`, donos ignorados, nível já em cm, cotas absolutas fora de [-500, 5000] cm descartadas), portando a lógica de `SibhAdapter.js`/`sibhTransformer.js` da stratolit, com fixtures reais. Medir o tamanho de `measurements/now`: acima de 5 MB, usar `hours=1` no catálogo ou `max_bytes`. Verificar com testes dos cenários "Posto de dono ignorado", "Posto próprio", "Lote com erro" e "Cota absoluta descartada"
- [x] 1.3 [backend] Compose: `SIBH_ENABLED`, `SIBH_CRON`, `SIBH_RATE_POR_S` e `SIBH_SKIP_OWNERS` sob `# --- SIBH`; verificar com `docker compose config`

## 2. Integração (Fase 2, após o merge, na sessão principal)

- [ ] 2.1 [testes] Fase 2 (após o merge, na sessão principal): registrar aqui o resultado da verificação integrada única (~3 h, cinco fontes, `develop`) para o SIBH: postos projetados, nenhuma estação de dono ignorado na fonte `sibh` e zero 429 do host do SIBH
- [x] 2.2 [docs] Fase 2 (após o merge, na sessão principal): README, linha do SIBH nas fontes, com o aviso de API não documentada; verificar contra o `.env.example`
- [x] 2.3 [docs] Fase 2 (após o merge, na sessão principal): `openspec/roadmap.md`, status da 4d

## 3. Atualizar micro skills

- [x] 3.1 [docs] Fase 2 (após o merge, na sessão principal): knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas (bloco curto do SIBH e o padrão de contrato estrito local na `kb-weather-sources`, mantendo ≤ 40 linhas); verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
- Fase 1: `pydantic` vem de `explant-shared`, não está em `services/explant-weather-worker/requirements.txt`.
- Fase 1: no SIBH não existe dono "DAEE"; o dono real é `SP ÁGUAS`. O teste "Posto próprio" usa um posto sintético DAEE.
