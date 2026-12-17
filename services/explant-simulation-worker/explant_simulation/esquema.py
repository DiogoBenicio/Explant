"""DDL do schema da saga (usado pela migração 0001 e pelos testes de integração)."""
from explant_shared.comum import schema_valido
from explant_shared.inbox import ddl_inbox
from explant_shared.outbox import ddl_outbox


def ddl_saga(schema: str, com_schema: bool = False) -> list[str]:
    """Outbox, inbox e `saga` do schema. O papel do serviço não cria schema: `com_schema` só nos testes."""
    s = schema_valido(schema)
    saida = ddl_outbox(s) if com_schema else ddl_outbox(s)[1:]
    saida.append(ddl_inbox(s))
    saida += [
        f"CREATE TABLE IF NOT EXISTS {s}.saga ("
        "id uuid PRIMARY KEY, status text NOT NULL, seq integer NOT NULL, parametros jsonb NOT NULL, "
        "correlation_id text NOT NULL, comando_clima_id text, prazo timestamptz NOT NULL, "
        "criado_em timestamptz NOT NULL DEFAULT now(), atualizado_em timestamptz NOT NULL DEFAULT now(), "
        "resultado jsonb, erro jsonb)",
        f"CREATE INDEX IF NOT EXISTS saga_comando_clima_idx ON {s}.saga (comando_clima_id)",
        f"CREATE INDEX IF NOT EXISTS saga_prazo_idx ON {s}.saga (prazo) "
        "WHERE status NOT IN ('concluida', 'falhou')",
    ]
    return saida
