# Tasks

## 1. Base do serviço

- [ ] 1.1 [backend] Tirar `explant-climate-worker` do profile `pendente`, criar o schema `climate` (outbox, inbox, `nasa_cache`) e o consumidor de `climate.series.build`; verificar com o serviço saudável no compose e o teste do cenário "Série montada" (NASA simulada)

## 2. Cálculo

- [ ] 2.1 [backend] Cliente NASA POWER com timeout, -999 e cache por ponto e dia; verificar com testes dos cenários "NASA com dia ausente" e "Pedido repetido"
- [ ] 2.2 [backend] Agregação diária das estações e fusão por variável com cobertura e raio; verificar com testes dos cenários "Origem mista", "Estação com dia incompleto" e "Sem estação no raio"
- [ ] 2.3 [backend] ET0 de Hargreaves e validação de parâmetros e falhas; verificar com testes dos cenários "Dia de exemplo", "Intervalo invertido" e "NASA fora e dia sem estação"

## 3. Verificação e documentação

- [ ] 3.1 [testes] Teste de equivalência: para a região 1 de 2024-10-15 a 2025-03-15 sem estação no raio, comparar a série com a tabela da Lambda (diferença de ET0 ≤ 0,01 mm em todos os dias); registrar o resultado no fim deste arquivo
- [ ] 3.2 [docs] README (série climática e variáveis `CLIMATE_*`), `config.yaml` e mapa do CLAUDE.md com `climate-series` → `kb-nasa-power`, `kb-messaging`, `kb-weather-sources`; verificar com `.claude/scripts/check-agent-system.sh` com código 0

## 4. Atualizar micro skills

- [ ] 4.1 [docs] knowledge-curator no modo retro atualiza as kb-* e o mapa do CLAUDE.md afetados pela change e pelas lacunas registradas; verificar com .claude/scripts/check-agent-system.sh com código 0

## Lacunas de contexto
