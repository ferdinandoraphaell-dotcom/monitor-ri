from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from helpers import company, doc

from monitor_ri.__main__ import main
from monitor_ri.config import Config
from monitor_ri.cvm import SourceError
from monitor_ri.message import format_failure, format_recovery, format_started
from monitor_ri.run import run_once
from monitor_ri.whatsapp import SendError

TZ = ZoneInfo("America/Sao_Paulo")
T0 = datetime(2026, 12, 12, 7, 0, tzinfo=TZ)  # antes das 08:00: sem heartbeat


class FakeCvm:
    def __init__(self, docs=(), unknown=(), tickers=("PETR4",), fail=False):
        self.docs, self.unknown, self.fail = list(docs), list(unknown), fail
        self.companies = [company(tickers)]
        self.downloads = 0

    def resolve_tickers(self, tickers):
        return self.companies, self.unknown

    def list_documents(self, companies, doc_types, since, until=None):
        if self.fail:
            raise SourceError("fora do ar")
        return list(self.docs)

    def download_pdf(self, d):
        self.downloads += 1
        return b"%PDF"


class FakeSummarizer:
    def __init__(self, reply="• resumo"):
        self.reply = reply

    def summarize(self, pdf, d):
        return self.reply


class FakeSender:
    def __init__(self, fail_containing=None):
        self.sent, self.fail_containing = [], fail_containing

    def send(self, text):
        if self.fail_containing and self.fail_containing in text:
            raise SendError("x")
        self.sent.append(text)


def cfg(tmp_path, tickers=("PETR4",)):
    return Config(tickers=list(tickers), doc_types=["Fato Relevante"], anthropic_api_key="k", callmebot_phone="55",
                  callmebot_apikey="a", state_salt="sal", state_path=Path(tmp_path) / "state.json",
                  healthcheck_url=None)


def run(c, cvm, sender, now=T0, summarizer=None, ping=lambda: None):
    return run_once(c, cvm, summarizer or FakeSummarizer(), sender, now, ping=ping, sleep=lambda s: None)


def docs3():
    return [doc(doc_id=str(i), title=f"Doc {i}", published_at=T0 - timedelta(hours=3 - i)) for i in range(3)]


def test_primeira_execucao_nao_envia_historico(tmp_path):
    c, s = cfg(tmp_path), FakeSender()
    run(c, FakeCvm(docs3()), s)
    assert s.sent == [format_started(1)]
    s2 = FakeSender()
    run(c, FakeCvm(docs3()), s2, now=T0 + timedelta(minutes=10))
    assert s2.sent == []


def test_doc_novo_enviado_uma_vez(tmp_path):
    c = cfg(tmp_path)
    run(c, FakeCvm(), FakeSender())
    s = FakeSender()
    novo = [doc(doc_id="9", title="Novo")]
    run(c, FakeCvm(novo), s, now=T0 + timedelta(minutes=10))
    run(c, FakeCvm(novo), s, now=T0 + timedelta(minutes=20))
    assert len(s.sent) == 1 and s.sent[0].startswith("📢 PETR4 · Fato Relevante\nNovo\n")
    assert "• resumo" in s.sent[0]


def test_falha_de_envio_reenvia_depois(tmp_path):
    c = cfg(tmp_path)
    run(c, FakeCvm(), FakeSender())
    s = FakeSender(fail_containing="Doc 1")
    run(c, FakeCvm(docs3()), s, now=T0 + timedelta(minutes=10))
    assert [m.splitlines()[1] for m in s.sent] == ["Doc 0", "Doc 2"]
    s2 = FakeSender()
    run(c, FakeCvm(docs3()), s2, now=T0 + timedelta(minutes=20))
    assert [m.splitlines()[1] for m in s2.sent] == ["Doc 1"]


def test_resumo_falha_envia_sem_resumo(tmp_path):
    c = cfg(tmp_path)
    run(c, FakeCvm(), FakeSender())
    s = FakeSender()
    run(c, FakeCvm([doc()]), s, summarizer=FakeSummarizer(reply=None))
    assert "(resumo indisponível)" in s.sent[0] and s.sent[0].endswith("https://exemplo/doc.pdf")


def test_alerta_falha_so_na_sexta(tmp_path):
    c, base = cfg(tmp_path), T0 - timedelta(hours=2)  # 05:00, longe do heartbeat das 08:00
    run(c, FakeCvm(), FakeSender(), now=base)
    s, pings = FakeSender(), []
    for i in range(8):
        run(c, FakeCvm(fail=True), s, now=base + timedelta(minutes=10 * (i + 1)), ping=lambda: pings.append(1))
    assert s.sent == [format_failure(6)] and pings == []
    run(c, FakeCvm(), s, now=base + timedelta(minutes=90), ping=lambda: pings.append(1))
    assert s.sent == [format_failure(6), format_recovery()] and pings == [1]


def test_poucas_falhas_nao_alertam_nem_recuperam(tmp_path):
    c = cfg(tmp_path)
    run(c, FakeCvm(), FakeSender())
    s = FakeSender()
    for i in range(3):
        run(c, FakeCvm(fail=True), s, now=T0 + timedelta(minutes=10 * (i + 1)))
    run(c, FakeCvm(), s, now=T0 + timedelta(minutes=40))
    assert s.sent == []


def test_falha_na_primeira_execucao_nao_marca_inicio(tmp_path):
    c, s = cfg(tmp_path), FakeSender()
    run(c, FakeCvm(fail=True), s)
    run(c, FakeCvm(docs3()), s, now=T0 + timedelta(minutes=10))
    assert s.sent == [format_started(1)]


def test_desconhecido_avisado_uma_vez(tmp_path):
    c, s = cfg(tmp_path), FakeSender()
    for i in range(3):
        run(c, FakeCvm(unknown=["XPTO11"]), s, now=T0 + timedelta(minutes=10 * i))
    assert sum("XPTO11" in m for m in s.sent) == 1


def test_heartbeat_diario(tmp_path):
    c = cfg(tmp_path)
    run(c, FakeCvm(), FakeSender(), now=datetime(2026, 12, 12, 7, 0, tzinfo=TZ))
    s = FakeSender()
    for h, m, d in [(7, 50, 12), (8, 0, 12), (8, 10, 12), (8, 0, 13)]:
        run(c, FakeCvm(), s, now=datetime(2026, 12, d, h, m, tzinfo=TZ))
    assert [x for x in s.sent if x.startswith("✅ Monitor RI ativo")] == [
        "✅ Monitor RI ativo · 0 documento(s) enviado(s) desde o último aviso.",
        "✅ Monitor RI ativo · 0 documento(s) enviado(s) desde o último aviso.",
    ]


def test_heartbeat_conta_enviados(tmp_path):
    c = cfg(tmp_path)
    run(c, FakeCvm(), FakeSender(), now=datetime(2026, 12, 12, 7, 0, tzinfo=TZ))
    s = FakeSender()
    run(c, FakeCvm(docs3()), s, now=datetime(2026, 12, 12, 7, 30, tzinfo=TZ))
    run(c, FakeCvm(docs3()), s, now=datetime(2026, 12, 12, 8, 0, tzinfo=TZ))
    assert s.sent[-1] == "✅ Monitor RI ativo · 3 documento(s) enviado(s) desde o último aviso."


def test_dois_tickers_uma_mensagem(tmp_path):
    c = cfg(tmp_path, tickers=("PETR3", "PETR4"))
    run(c, FakeCvm(tickers=("PETR3", "PETR4")), FakeSender())
    s = FakeSender()
    run(c, FakeCvm([doc(tickers=("PETR3", "PETR4"))], tickers=("PETR3", "PETR4")), s)
    assert len(s.sent) == 1 and s.sent[0].startswith("📢 PETR3/PETR4 ·")


def test_estado_nao_contem_ids_em_claro(tmp_path):
    c = cfg(tmp_path)
    run(c, FakeCvm([doc(doc_id="1600251")]), FakeSender())
    assert "1600251" not in c.state_path.read_text(encoding="utf-8")


def test_logs_silenciosos(tmp_path, capsys):
    env = {"TICKERS": "PETR4", "ANTHROPIC_API_KEY": "k", "CALLMEBOT_PHONE": "55", "CALLMEBOT_APIKEY": "a",
           "STATE_SALT": "sal", "STATE_PATH": str(tmp_path / "state.json")}
    novo = [doc(doc_id="1600251", title="Titulo Secreto")]
    assert main(env, make_deps=lambda c: (FakeCvm(), FakeSummarizer(), FakeSender()), now=T0) == 0
    assert main(env, make_deps=lambda c: (FakeCvm(novo), FakeSummarizer(), FakeSender()), now=T0) == 0
    out = capsys.readouterr()
    for segredo in ("PETR4", "Titulo Secreto", "1600251", "exemplo"):
        assert segredo not in out.out + out.err


def test_config_invalida_retorna_2(capsys):
    assert main({"TICKERS": "PETR4"}) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().out


# --- correções da revisão final ---

class ExplodingSender(FakeSender):
    """Envia N mensagens e então simula o job sendo morto."""
    def __init__(self, ok):
        super().__init__()
        self.ok = ok

    def send(self, text):
        if len(self.sent) >= self.ok:
            raise KeyboardInterrupt
        self.sent.append(text)


def test_execucao_interrompida_nao_reenvia_os_ja_enviados(tmp_path):
    import pytest
    c = cfg(tmp_path)
    run(c, FakeCvm(), FakeSender())
    with pytest.raises(KeyboardInterrupt):
        run(c, FakeCvm(docs3()), ExplodingSender(ok=2), now=T0 + timedelta(minutes=10))
    s = FakeSender()
    run(c, FakeCvm(docs3()), s, now=T0 + timedelta(minutes=20))
    assert [m.splitlines()[1] for m in s.sent] == ["Doc 2"]


def test_orcamento_de_tempo_deixa_resto_para_depois(tmp_path):
    c = cfg(tmp_path)
    run(c, FakeCvm(), FakeSender())
    t = iter([0, 0, 400, 400, 400, 400])  # início, 1º doc ok, depois estoura o orçamento
    s = FakeSender()
    run_once(c, FakeCvm(docs3()), FakeSummarizer(), s, T0, sleep=lambda x: None, clock=lambda: next(t))
    assert [m.splitlines()[1] for m in s.sent] == ["Doc 0"]
    s2 = FakeSender()
    run(c, FakeCvm(docs3()), s2, now=T0 + timedelta(minutes=10))
    assert [m.splitlines()[1] for m in s2.sent] == ["Doc 1", "Doc 2"]


def test_falha_de_envio_persistente_desiste_apos_3_tentativas(tmp_path):
    c = cfg(tmp_path)
    run(c, FakeCvm(), FakeSender())
    for i in range(3):
        run(c, FakeCvm([doc()]), FakeSender(fail_containing="Aprovação"), now=T0 + timedelta(minutes=10 * (i + 1)))
    s = FakeSender()
    run(c, FakeCvm([doc()]), s, now=T0 + timedelta(minutes=40))
    assert s.sent == []


def test_log_e_constante(tmp_path, capsys):
    env = {"TICKERS": "PETR4", "ANTHROPIC_API_KEY": "k", "CALLMEBOT_PHONE": "55", "CALLMEBOT_APIKEY": "a",
           "STATE_SALT": "sal", "STATE_PATH": str(tmp_path / "state.json")}
    main(env, make_deps=lambda c: (FakeCvm(), FakeSummarizer(), FakeSender()), now=T0)
    main(env, make_deps=lambda c: (FakeCvm([doc()]), FakeSummarizer(), FakeSender()), now=T0)
    assert capsys.readouterr().out.splitlines() == ["execução concluída", "execução concluída"]


def test_erro_inesperado_imprime_so_o_tipo(tmp_path, capsys):
    class Boom(FakeCvm):
        def list_documents(self, *a, **k):
            raise ValueError("PETR4 segredo https://x")
    env = {"TICKERS": "PETR4", "ANTHROPIC_API_KEY": "k", "CALLMEBOT_PHONE": "55", "CALLMEBOT_APIKEY": "a",
           "STATE_SALT": "sal", "STATE_PATH": str(tmp_path / "state.json")}
    assert main(env, make_deps=lambda c: (Boom(), FakeSummarizer(), FakeSender()), now=T0) == 1
    out = capsys.readouterr()
    assert "ValueError" in out.out and "segredo" not in out.out + out.err


def test_cliente_anthropic_com_timeout_curto():
    from monitor_ri.__main__ import _real_deps
    _, summarizer, _ = _real_deps(cfg("."))
    client = summarizer._client
    assert client.timeout == 60 and client.max_retries == 1
