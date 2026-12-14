# Spec Delta

## ADDED Requirements

### Requirement: Projeção das simulações
O serviço de projeção SHALL manter no schema de leitura, a partir dos eventos `simulation.*`, o estado atual de cada simulação, os instantes de cada transição e o resultado ou o erro final.

#### Scenario: Simulação concluída projetada
- **WHEN** um `simulation.completed` é publicado
- **THEN** a simulação aparece na leitura com `status` "concluida" e o resultado completo

#### Scenario: Transição fora de ordem
- **WHEN** o evento de `clima_solicitado` chega depois do `simulation.completed`
- **THEN** o estado projetado continua "concluida"
