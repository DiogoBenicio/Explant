"""Exceções do worker (sem AquaCrop, para a saga importar sem o modelo)."""


class ParametroInvalido(ValueError):
    """Região, água ou cultura rejeitada pelo modelo; só ela vira `parametros_invalidos` na saga."""
