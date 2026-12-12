from monitor_ri.state import State, add_seen, doc_key, is_seen, load_state, prune, save_state


def test_doc_key_depende_do_sal():
    assert doc_key("123", "a") != doc_key("123", "b")
    assert doc_key("123", "a") == doc_key("123", "a")
    assert "123" not in doc_key("123", "a")


def test_ida_e_volta(tmp_path):
    p = tmp_path / "s" / "state.json"
    s = State(seen=["x"], consecutive_failures=2, last_heartbeat_date="2026-12-12",
              sent_since_heartbeat=3, warned_unknown=["u"])
    save_state(p, s)
    assert load_state(p) == s


def test_arquivo_ausente_e_none(tmp_path):
    assert load_state(tmp_path / "nao.json") is None


def test_json_corrompido_e_none(tmp_path):
    p = tmp_path / "state.json"
    p.write_text("{quebrado")
    assert load_state(p) is None


def test_campos_ausentes_assumem_padrao(tmp_path):
    p = tmp_path / "state.json"
    p.write_text('{"seen": []}')
    assert load_state(p) == State()


def test_add_seen_ignora_repetido():
    s = State()
    add_seen(s, "a")
    add_seen(s, "a")
    assert s.seen == ["a"] and is_seen(s, "a") and not is_seen(s, "b")


def test_prune_mantem_os_mais_recentes():
    s = State()
    for i in range(10):
        add_seen(s, f"k{i}")
    add_seen(s, "k9")
    prune(s, keep=3)
    assert s.seen == ["k7", "k8", "k9"]
