from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from helpers import company, doc
from test_run import TZ, FakeCvm, FakeSender, FakeSummarizer, cfg

from monitor_ri.__main__ import main
from monitor_ri.alert_messages import format_alerts_failure, format_quote_not_found
from monitor_ri.alerts import run_alerts
from monitor_ri.cvm import SourceError
from monitor_ri.movements import GROUPS, Movements, Totals
from monitor_ri.quotes import Quote, QuoteError, QuoteNotFound
from monitor_ri.run import run_once


def em(d, h, m=0):
    return datetime(2026, 12, d, h, m, tzinfo=TZ)


TER = em(22, 11, 20)


class FakeQuotes:
    """prices: ticker -> preço, (preço, mínima) ou exceção. Fechamentos anteriores: 100."""
    def __init__(self, at=None, **prices):
        self.at, self.prices, self.calls = at, prices, 0

    def get_quote(self, ticker):
        self.calls += 1
        p = self.prices[ticker]
        if isinstance(p, Exception):
            raise p
        price, low = p if isinstance(p, tuple) else (p, p)
        return Quote(ticker, price, low, self.at, 100.0, 100.0)


class Cvm:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, 0

    def resolve_tickers(self, tickers):
        self.calls += 1
        if self.fail:
            raise SourceError("x")
        roots = {}
        for t in tickers:
            roots.setdefault(t[:4], []).append(t)
        return [company(ts, name=r, cvm_code=r) for r, ts in roots.items()], []


class Vlmo:
    """months: raiz do ticker -> último mês divulgado."""
    def __init__(self, fail=False, **months):
        self.fail, self.months, self.loads = fail, months, 0

    def load(self, today):
        self.loads += 1
        if self.fail:
            raise SourceError("x")
        return self

    def movements(self, code, months=12):
        month = self.months.get(code)
        if month is None:
            return None
        totals = {g: Totals() for g in GROUPS} | {"Controladores": Totals(sold=10, sold_value=100.0)}
        return Movements(month, month, totals, month, 0, 0, "https://exemplo/form")


@pytest.fixture
def c(tmp_path):
    return cfg(tmp_path)


def go(c, quotes=None, now=TER, sender=None, cvm=None, vlmo=None, **kw):
    sender = sender or FakeSender()
    if quotes is None:
        quotes = FakeQuotes(**{t: 100.0 for t in c.tickers})
    if quotes.at is None:
        quotes.at = now
    run_alerts(c, quotes, cvm or Cvm(), vlmo or Vlmo(), sender, now, sleep=lambda s: None, **kw)
    return sender.sent


# --- quedas ---

def test_um_aviso_por_dia(c):
    assert [m.splitlines()[0] for m in go(c, FakeQuotes(PETR4=95.0))] == ["📉 PETR4 · -5,0% hoje · -5,0% em 2 pregões"]
    assert go(c, FakeQuotes(PETR4=90.0), TER + timedelta(minutes=10)) == []
    assert len(go(c, FakeQuotes(PETR4=95.0), em(23, 11, 20))) == 1


def test_usa_limites_da_config(c):
    assert go(replace(c, drop_day_pct=8.0, drop_2d_pct=8.0), FakeQuotes(PETR4=95.0)) == []


def test_uma_mensagem_por_empresa(tmp_path):
    c = cfg(tmp_path, tickers=("PETR3", "PETR4"))
    sent = go(c, FakeQuotes(PETR3=95.0, PETR4=90.0))
    assert len(sent) == 1 and "PETR3" in sent[0]


@pytest.mark.parametrize("now,at", [
    (em(26, 11), em(26, 11)),         # sábado
    (em(22, 9, 50), em(22, 9, 50)),   # antes da abertura
    (em(22, 11), em(21, 18)),         # cotação de ontem
    (em(22, 22, 10), em(21, 18)),     # feriado: nem aviso, nem falha
])
def test_fora_do_pregao_nao_avisa(c, now, at):
    assert go(c, FakeQuotes(at=at, PETR4=(90.0, 80.0)), now) == []


def test_final_pega_queda_que_se_recuperou(c):
    assert go(c, FakeQuotes(PETR4=(99.0, 95.0)), em(22, 18, 20)) == []
    sent = go(c, FakeQuotes(at=em(22, 18, 5), PETR4=(99.0, 95.0)), em(22, 18, 30))
    assert "Mínima do dia: R$ 95,00 · último preço: R$ 99,00" in sent[0]
    depois = FakeQuotes(PETR4=(99.0, 95.0))
    assert go(c, depois, em(22, 18, 40)) == [] and depois.calls == 0


def test_envio_falhou_e_preco_recuperou(c):
    go(c, FakeQuotes(PETR4=95.0), sender=FakeSender(fail_containing="PETR4"))
    assert go(c, FakeQuotes(PETR4=(99.0, 95.0)), TER + timedelta(minutes=10)) == []
    assert len(go(c, FakeQuotes(PETR4=(99.0, 95.0)), em(22, 18, 30))) == 1


class Falho(FakeSender):
    """Falha nos textos que contêm o trecho e conta as tentativas."""
    def __init__(self, trecho):
        super().__init__(trecho)
        self.tentativas = 0

    def send(self, text):
        self.tentativas += self.fail_containing in text
        super().send(text)


def test_apos_3_falhas_ao_vivo_a_checagem_final_ainda_avisa(c):
    s = Falho("PETR4")
    for i in range(5):
        go(c, FakeQuotes(PETR4=95.0), TER + timedelta(minutes=10 * i), s)
    assert s.tentativas == 3
    assert len(go(c, FakeQuotes(PETR4=(99.0, 95.0)), em(22, 18, 30))) == 1
    assert go(c, FakeQuotes(PETR4=(99.0, 95.0)), em(22, 22, 10)) == []


def test_envio_nunca_funciona_gera_aviso_de_falha(c):
    s = Falho("PETR4")
    for i in range(5):
        go(c, FakeQuotes(PETR4=95.0), em(22, 18, 30) + timedelta(minutes=10 * i), s)
    assert s.tentativas == 3
    assert go(c, FakeQuotes(PETR4=95.0), em(22, 22, 10)) == [format_alerts_failure()]


def test_uma_tentativa_por_empresa_por_execucao(tmp_path):
    c, s = cfg(tmp_path, tickers=("PETR3", "PETR4")), Falho("PETR")
    go(c, FakeQuotes(PETR3=95.0, PETR4=95.0), sender=s)
    assert s.tentativas == 1


def test_sem_queda_nao_consulta_a_cvm(c):
    go(c)                                   # a checagem mensal do dia acontece aqui
    cvm, vlmo = Cvm(), Vlmo()
    go(c, now=TER + timedelta(minutes=10), cvm=cvm, vlmo=vlmo)
    assert cvm.calls == vlmo.loads == 0


def test_varias_quedas_baixam_a_cvm_uma_vez(tmp_path):
    c, vlmo = cfg(tmp_path, tickers=("AAAA3", "BBBB3", "CCCC3")), Vlmo(AAAA="2026-11")
    sent = go(c, FakeQuotes(AAAA3=95.0, BBBB3=95.0, CCCC3=95.0), vlmo=vlmo)
    assert len(sent) == 3 and vlmo.loads == 1
    assert "Controladores: venderam 10" in sent[0] and "Movimentações indisponíveis" in sent[1]


@pytest.mark.parametrize("cvm,vlmo", [(Cvm(fail=True), Vlmo(PETR="2026-11")), (Cvm(), Vlmo(fail=True))])
def test_falha_da_cvm_nao_impede_o_aviso(c, cvm, vlmo):
    assert "Movimentações indisponíveis" in go(c, FakeQuotes(PETR4=95.0), cvm=cvm, vlmo=vlmo)[0]


def test_falha_de_cotacao_nao_afeta_as_outras_e_avisa_a_noite(tmp_path):
    c = cfg(tmp_path, tickers=("AAAA3", "BBBB3"))
    ruim = {"AAAA3": QuoteError("x"), "BBBB3": 95.0}
    assert "BBBB3" in go(c, FakeQuotes(**ruim))[0]
    assert go(c, FakeQuotes(**ruim), em(22, 18, 30)) == []
    assert go(c, FakeQuotes(**ruim), em(22, 22, 10)) == [format_alerts_failure()]
    assert go(c, FakeQuotes(**ruim), em(22, 22, 20)) == []


def test_ticker_inexistente_avisado_uma_vez(tmp_path):
    c = cfg(tmp_path, tickers=("XPTO3", "PETR4"))
    precos = {"XPTO3": QuoteNotFound("x"), "PETR4": 100.0}
    assert go(c, FakeQuotes(**precos)) == [format_quote_not_found(["XPTO3"])]
    assert go(c, FakeQuotes(**precos), em(22, 22, 10)) == []
    assert go(c, FakeQuotes(**precos), em(23, 11)) == []


def test_todos_inexistentes_e_falha_da_fonte(tmp_path):
    c = cfg(tmp_path, tickers=("AAAA3", "BBBB3"))
    q = {"AAAA3": QuoteNotFound("x"), "BBBB3": QuoteNotFound("x")}
    assert go(c, FakeQuotes(**q)) == []
    assert go(c, FakeQuotes(**q), em(22, 22, 10)) == [format_alerts_failure()]


def test_cotacoes_paradas_ha_dias_sao_falha(c):
    assert go(c, FakeQuotes(at=em(14, 18), PETR4=100.0), em(22, 22, 10)) == [format_alerts_failure()]


def test_orcamento_de_tempo(tmp_path):
    c = cfg(tmp_path, tickers=("AAAA3", "BBBB3"))
    relogio = iter([0, 0] + [130] * 20)
    sent = go(c, FakeQuotes(AAAA3=95.0, BBBB3=95.0), clock=lambda: next(relogio))
    assert len(sent) == 1 and "AAAA3" in sent[0]
    assert "BBBB3" in go(c, FakeQuotes(AAAA3=95.0, BBBB3=95.0), TER + timedelta(minutes=10))[0]


def test_estado_sem_ticker_em_claro(c):
    go(c, FakeQuotes(PETR4=95.0), vlmo=Vlmo(PETR="2026-11"))
    texto = c.state_path.with_name("alerts.json").read_text(encoding="utf-8")
    assert "PETR" not in texto and not c.state_path.exists()


# --- resumo mensal ---

def test_mensal_primeira_vez_so_registra_depois_avisa(tmp_path):
    c = cfg(tmp_path, tickers=("AAAA3", "BBBB3"))
    assert go(c, vlmo=Vlmo(AAAA="2026-10", BBBB="2026-10")) == []
    sent = go(c, now=em(23, 9), vlmo=Vlmo(AAAA="2026-11", BBBB="2026-10"))
    assert len(sent) == 1 and sent[0].startswith("📊 Negociações de nov/26\n\nAAAA3")
    v = Vlmo(AAAA="2026-11", BBBB="2026-11")
    assert go(c, now=em(23, 9, 10), vlmo=v) == [] and v.loads == 0
    sent = go(c, now=em(26, 9), vlmo=v)     # sábado também vale
    assert len(sent) == 1 and sent[0].startswith("📊 Negociações de nov/26 · complemento\n\nBBBB3")
    assert go(c, now=em(27, 9), vlmo=v) == []


def test_mensal_falha_da_cvm_tenta_de_novo(c):
    go(c, vlmo=Vlmo(PETR="2026-10"))
    assert go(c, now=em(23, 9), vlmo=Vlmo(fail=True)) == []
    assert len(go(c, now=em(23, 9, 10), vlmo=Vlmo(PETR="2026-11"))) == 1


def test_mensal_falha_de_envio_tenta_de_novo(c):
    go(c, vlmo=Vlmo(PETR="2026-10"))
    go(c, now=em(23, 9), vlmo=Vlmo(PETR="2026-11"), sender=FakeSender(fail_containing="📊"))
    sent = go(c, now=em(23, 9, 10), vlmo=Vlmo(PETR="2026-11"))
    assert len(sent) == 1 and "complemento" not in sent[0]


def test_mensal_nao_perde_o_mes_apos_falhas_de_envio(c):
    go(c, vlmo=Vlmo(PETR="2026-10"))
    s = Falho("📊")
    for i in range(5):
        go(c, now=em(23, 9) + timedelta(minutes=10 * i), vlmo=Vlmo(PETR="2026-11"), sender=s)
    assert s.tentativas == 3
    assert len(go(c, now=em(26, 9), vlmo=Vlmo(PETR="2026-11"))) == 1


class VlmoComErro(Vlmo):
    def movements(self, code, months=12):
        if code == "AAAA":
            raise SourceError("linha malformada")
        return super().movements(code, months)


def test_dados_ruins_de_uma_empresa_nao_afetam_as_outras(tmp_path):
    c = cfg(tmp_path, tickers=("AAAA3", "BBBB3"))
    go(c, vlmo=Vlmo(BBBB="2026-10"))
    sent = go(c, FakeQuotes(AAAA3=95.0, BBBB3=95.0), em(23, 11), vlmo=VlmoComErro(BBBB="2026-11"))
    assert "Movimentações indisponíveis" in sent[0] and sent[1].startswith("📉 BBBB3")
    assert sent[2].startswith("📊 Negociações de nov/26\n\nBBBB3") and len(sent) == 3


def test_aviso_de_ticker_invalido_e_salvo_mesmo_com_erro_depois(tmp_path):
    class Quebrado(Vlmo):
        def load(self, today):
            raise ValueError("x")
    c = cfg(tmp_path, tickers=("XPTO3", "PETR4"))
    precos, s = {"XPTO3": QuoteNotFound("x"), "PETR4": 100.0}, FakeSender()
    for i in range(3):
        with pytest.raises(ValueError):
            go(c, FakeQuotes(**precos), TER + timedelta(minutes=10 * i), s, vlmo=Quebrado())
    assert s.sent == [format_quote_not_found(["XPTO3"])]


def test_mensal_so_a_partir_das_9h(c):
    v = Vlmo(PETR="2026-11")
    go(c, now=em(22, 8, 50), vlmo=v)
    assert v.loads == 0


# --- integração com main ---

def env(tmp_path):
    return {"TICKERS": "PETR4", "ANTHROPIC_API_KEY": "k", "CALLMEBOT_PHONE": "55", "CALLMEBOT_APIKEY": "a",
            "STATE_SALT": "sal", "STATE_PATH": str(tmp_path / "state.json")}


def test_main_roda_os_dois(tmp_path, capsys):
    s = FakeSender()
    q = FakeQuotes(at=TER, PETR4=95.0)
    assert main(env(tmp_path), make_deps=lambda c: (FakeCvm(), FakeSummarizer(), s), now=TER,
                make_alert_deps=lambda c: (q, Vlmo())) == 0
    assert s.sent[0].startswith("📉 PETR4") and s.sent[1].startswith("🔔 Monitor RI iniciado")
    assert capsys.readouterr().out == "execução concluída\n"


def test_erro_nos_alertas_nao_impede_comunicados(tmp_path, capsys):
    run_once(cfg(tmp_path), FakeCvm(), FakeSummarizer(), FakeSender(), TER)
    s = FakeSender()
    q = FakeQuotes(at=TER, PETR4=ValueError("PETR4 segredo"))
    assert main(env(tmp_path), make_deps=lambda c: (FakeCvm([doc()]), FakeSummarizer(), s), now=TER,
                make_alert_deps=lambda c: (q, Vlmo())) == 1
    assert any(m.startswith("📢 PETR4") for m in s.sent)
    out = capsys.readouterr()
    assert "ValueError" in out.out and "PETR4" not in out.out + out.err


def test_deps_reais_dos_alertas():
    from monitor_ri.__main__ import _real_alert_deps
    from monitor_ri.movements import VlmoClient
    from monitor_ri.quotes import YahooClient
    q, v = _real_alert_deps(None)
    assert isinstance(q, YahooClient) and isinstance(v, VlmoClient)
