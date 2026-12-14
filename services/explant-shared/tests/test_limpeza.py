from explant_shared.inbox import ddl_inbox


def test_ddl_inbox():
    ddl = ddl_inbox("projector")
    assert "projector.inbox" in ddl
    assert "consumidor text NOT NULL" in ddl
    assert "PRIMARY KEY (message_id, consumidor)" in ddl
