import json
from datetime import date, datetime, timedelta

import pytest
from helpers import doc
from test_alerts import Vlmo
from test_run import TZ, FakeCvm, FakeSender, FakeSummarizer, cfg

from monitor_ri import radar
from monitor_ri.__main__ import main
from monitor_ri.cvm import SourceError
from monitor_ri.models import RawDocument
from monitor_ri.proventos import Item, Report, ReportError
from monitor_ri.quotes import History, Quote, QuoteError, QuoteNotFound
from monitor_ri.radar import run_radar
from monitor_ri.run import run_once


def em(d, h, m=0):
    return datetime(2026, 12, d, h, m, tzinfo=TZ)


TER = em(22, 11, 20)
COM = date(2026, 12, 28)


class Cvm:
    """docs: lista de RawDocument; reports: doc_id -> Report ou exceção (na leitura) ou SourceError (no download)."""
    def __init__(self):
        self.docs, self.reports, self.fail, self.downloads = [], {}, False, []

    def add(self, report, at=TER, code="1", doc_id=None):
        doc_id = doc_id or f"r{len(self.docs)}"
        self.docs.append(RawDocument(doc_id, code, f"EMPRESA {code}", "Relatório Proventos", "", at,
                                     f"https://exemplo/{doc_id}", "x"))
        self.reports[doc_id] = report
        return doc_id

    def announce(self, title, tipo="Aviso aos Acionistas", at=TER, code="1"):
        self.docs.append(RawDocument(f"a{len(self.docs)}", code, "E", tipo, title, at, "u", "x"))

    def list_all(self, types, since, until=None):
        if self.fail:
            raise SourceError("x")
        return [d for d in self.docs if since <= d.published_at <= until]

    def download_pdf(self, d):
        self.downloads.append(d.doc_id)
        if isinstance(self.reports.get(d.doc_id), SourceError):
            raise self.reports[d.doc_id]
        return d.doc_id.encode()


class Quotes:
    """Fechamentos anteriores a 22/12: sempre 10. prices: ticker -> preço atual ou exceção."""
    def __init__(self, volume=1_000_000, **prices):
        self.prices, self.volume, self.at, self.calls, self.splits = prices, volume, None, 0, ()

    def _price(self, t):
        self.calls += 1
        p = self.prices.get(t, 10.0)
        if isinstance(p, Exception):
            raise p
        return p

    def get_history(self, t):
        p = self._price(t)
        v = self.volume[t] if isinstance(self.volume, dict) else self.volume
        return History(t, p, self.at, tuple((date(2026, 12, 22) - timedelta(days=i), 10.0, v) for i in range(60, 0, -1)), self.splits)

    def get_quote(self, t):
        p = self._price(t)
        return Quote(t, p, p, self.at, 10.0, 10.0)


class IA(FakeSummarizer):
    def __init__(self, kind=None):
        super().__init__()
        self.kind, self.asked = kind, []

    def classify_provento(self, pdf, value):
        self.asked.append((pdf.decode(), round(value, 6)))
        return self.kind


def rep(valor=0.38, pid="1", versao=1, com=COM, pay=date(2027, 1, 12), dia=date(2026, 12, 22), parc=False, aprov=None, **valores):
    return Report(pid, versao, dia, com, tuple(Item(t, v, pay, parc) for t, v in (valores or {"ABCD3": valor}).items()), aprov or dia)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Radar já inicializado, sem nenhum relatório."""
    cvm = Cvm()

    def fake_parse(pdf, delivered):
        r = cvm.reports[pdf.decode()]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(radar, "parse_report", fake_parse)
    e = Env(cfg(tmp_path), cvm)
    e.go(em(22, 6))
    return e


class Env:
    def __init__(self, c, cvm):
        self.c, self.cvm, self.q, self.ia = c, cvm, Quotes(), IA()

    def go(self, now=TER, sender=None, at=None, **kw):
        sender = sender or FakeSender()
        self.q.at = at or now
        run_radar(self.c, self.cvm, self.q, self.ia, sender, now, sleep=lambda s: None, **kw)
        return sender.sent

    @property
    def state(self):
        return json.loads(self.c.state_path.with_name("radar.json").read_text(encoding="utf-8"))


def primeira(msgs):
    return [m.splitlines()[0] for m in msgs]


def test_primeira_execucao_so_registra(tmp_path, env):
    env.c.state_path.with_name("radar.json").unlink()
    env.cvm.add(rep())
    assert env.go() == [] and env.cvm.downloads == []
    assert env.go(TER + timedelta(minutes=10)) == []


def test_provento_novo_uma_vez(env):
    env.cvm.add(rep())
    sent = env.go()
    assert primeira(sent) == ["💰 ABCD3 · provento de R$ 0,38 (3,8%)"]
    assert "Comprar até: 28/12 · Pagamento: 12/01" in sent[0] and sent[0].endswith("https://exemplo/r0")
    assert env.go(TER + timedelta(minutes=10)) == []


@pytest.mark.parametrize("r,volume", [(rep(0.19), 10**6), (rep(), 400_000), (rep(com=date(2026, 12, 21)), 10**6),
                                      (Report("1", 1, date(2026, 12, 22), COM, (), COM), 10**6)])
def test_nao_avisa_o_que_nao_interessa(env, r, volume):
    env.cvm.add(r)
    env.q.volume = volume
    assert env.go() == []
    assert env.go(em(23, 11)) == []


def test_minimo_exato_de_2_por_cento(env):
    env.cvm.add(rep(0.2))
    assert len(env.go()) == 1


def test_abaixo_do_minimo_nao_consulta_preco_de_novo(env):
    env.cvm.add(rep(0.1))
    env.go()
    n = env.q.calls
    env.go(TER + timedelta(minutes=10))
    assert env.q.calls == n


def test_dois_relatorios_separados_sao_somados(env):
    env.cvm.add(rep(0.12))
    assert env.go() == []
    env.cvm.add(rep(0.12, pid="2"), at=TER + timedelta(minutes=5))
    assert primeira(env.go(TER + timedelta(minutes=10))) == ["💰 ABCD3 · provento de R$ 0,24 (2,4%)"]


def test_empresas_diferentes_nao_se_somam(env):
    env.cvm.add(rep(0.12))
    env.cvm.add(rep(pid="2", WXYZ3=0.12), code="2")
    assert env.go() == []


def test_relatorio_a_mais_depois_do_aviso_vira_correcao(env):
    env.cvm.add(rep(0.3))
    env.go()
    env.cvm.add(rep(0.1, pid="2"), at=TER + timedelta(minutes=5))
    sent = env.go(TER + timedelta(minutes=10))
    assert len(sent) == 1 and sent[0].startswith("✏️ ABCD3") and "Valor: R$ 0,30 → R$ 0,40 · novo alvo (+4,0%): R$ 10,40" in sent[0]


def test_versao_nova_identica_nao_avisa(env):
    env.cvm.add(rep())
    env.go()
    env.cvm.add(rep(versao=2), at=TER + timedelta(minutes=5))
    assert env.go(TER + timedelta(minutes=10)) == []


def test_versao_nova_com_outra_data(env):
    env.cvm.add(rep())
    env.go()
    env.cvm.add(rep(versao=2, com=date(2026, 12, 29), dia=date(2026, 12, 21)), at=TER + timedelta(minutes=5))
    sent = env.go(TER + timedelta(minutes=10))
    assert len(sent) == 1 and "Data com: 28/12 → 29/12" in sent[0]
    assert env.go(em(28, 10)) == []
    assert primeira(env.go(em(29, 10))) == ["⏰ ABCD3: hoje é a data com · +0,0% desde o aviso"]


def test_versao_nova_com_outro_numero_substitui_a_anterior(env):
    """A CVM às vezes troca o número do provento na reapresentação."""
    env.cvm.add(rep(0.38))
    env.cvm.add(rep(0.6, pid="2"))
    env.go()
    env.cvm.add(rep(0.3801, pid="3", versao=2, dia=date(2026, 12, 21), aprov=date(2026, 12, 22)), at=em(23, 10))
    assert env.go(em(23, 11)) == []
    env.cvm.add(rep(0.5, pid="4", versao=2), at=em(23, 12))
    sent = env.go(em(23, 13))
    assert len(sent) == 1 and "Valor: R$ 0,98 → R$ 0,88" in sent[0]


def test_versao_nova_de_outra_aprovacao_e_outro_provento(env):
    env.cvm.add(rep(0.3))
    env.go()
    env.cvm.add(rep(0.3, pid="2", versao=2, aprov=date(2026, 12, 15), com=date(2026, 12, 30)), at=em(23, 10))
    assert primeira(env.go(em(23, 11))) == ["💰 ABCD3 · provento de R$ 0,30 (3,0%)"]


def test_versao_nova_que_passa_do_minimo(env):
    env.cvm.add(rep(0.1))
    env.go()
    env.cvm.add(rep(0.3, versao=2), at=TER + timedelta(minutes=5))
    assert primeira(env.go(TER + timedelta(minutes=10))) == ["💰 ABCD3 · provento de R$ 0,30 (3,0%)"]


def test_duas_classes_acompanha_a_de_maior_giro(env):
    env.cvm.add(rep(ABCD3=0.38, ABCD4=0.38))
    env.q.volume = {"ABCD3": 600_000, "ABCD4": 900_000}
    sent = env.go()
    assert len(sent) == 1 and primeira(sent)[0].startswith("💰 ABCD3") and "💰 ABCD4" in sent[0]
    env.q.prices = {"ABCD3": 11.0, "ABCD4": 10.0}
    assert env.go(em(23, 11)) == []
    env.q.prices = {"ABCD4": 10.4}
    assert primeira(env.go(em(23, 12))) == ["🎯 ABCD4 atingiu o alvo: +4,0% desde o aviso"]


def test_alvo_encerra_o_acompanhamento(env):
    env.cvm.add(rep())
    env.go()
    env.q.prices = {"ABCD3": 10.4}
    assert primeira(env.go(em(23, 11))) == ["🎯 ABCD3 atingiu o alvo: +4,0% desde o aviso"]
    assert env.go(em(23, 11, 10)) == [] and env.go(em(28, 10)) == []


def test_lembrete_na_data_com(env):
    env.cvm.add(rep())
    env.go()
    env.q.prices = {"ABCD3": 10.1}
    assert env.go(em(28, 9, 50)) == []
    assert env.go(em(28, 10, 0), at=em(23, 18)) == []       # cotação ainda é de outro dia
    assert primeira(env.go(em(28, 10, 10))) == ["⏰ ABCD3: hoje é a data com · +1,0% desde o aviso"]
    assert env.go(em(28, 10, 20)) == []


def test_sem_lembrete_se_o_aviso_saiu_na_propria_data_com(env):
    env.cvm.add(rep(com=date(2026, 12, 22)))
    assert len(env.go()) == 1
    assert env.go(TER + timedelta(minutes=10)) == []


def test_download_falha_tenta_de_novo_e_so_avisa_apos_48h(env):
    i = env.cvm.add(SourceError("html"))
    assert env.go() == [] and env.go(em(23, 11)) == []
    assert primeira(env.go(em(24, 11, 30))) == ["⚠️ Radar: EMPRESA 1 publicou um provento que não consegui ler. Confira:"]
    env.cvm.reports[i] = rep()
    assert env.go(em(24, 11, 40)) == []


def test_download_volta_a_funcionar(env):
    i = env.cvm.add(SourceError("html"))
    env.go()
    env.cvm.reports[i] = rep()
    assert len(env.go(TER + timedelta(minutes=10))) == 1


def test_ilegiveis_no_maximo_3_por_dia(env):
    for i in range(5):
        env.cvm.add(ReportError("x"), code=str(i))
    assert len(env.go()) == 3
    assert env.go(TER + timedelta(minutes=10)) == []


def test_sem_cotacao_tenta_de_novo(env):
    env.cvm.add(rep())
    env.q.prices = {"ABCD3": QuoteError("x")}
    assert env.go() == []
    env.q.prices = {}
    assert len(env.go(TER + timedelta(minutes=10))) == 1


def test_acao_sem_negociacao_e_ignorada(env):
    env.cvm.add(rep(ABCD3=0.38, ABCD4=0.38))
    env.q.prices = {"ABCD3": QuoteNotFound("x")}
    assert primeira(env.go()) == ["💰 ABCD4 · provento de R$ 0,38 (3,8%)"]


def test_envio_falha_3_vezes_e_tenta_no_dia_seguinte(env):
    env.cvm.add(rep())
    for i in range(4):
        env.go(TER + timedelta(minutes=10 * i), FakeSender(fail_containing="💰"))
    assert env.go(TER + timedelta(minutes=40)) == []
    assert len(env.go(em(23, 10))) == 1


def test_anuncio_a_noite_usa_o_ultimo_fechamento(env):
    env.cvm.add(rep(), at=em(22, 21))
    sent = env.go(em(22, 21, 10), at=em(21, 18))
    assert "(fechamento de 21/12)" in sent[0]


# --- tipo ---

def test_titulo_claro_dispensa_a_ia(env):
    env.cvm.add(rep())
    env.cvm.announce("Deliberação de JCP")
    env.cvm.announce("Pagamento de Dividendos", code="2")
    assert "Tipo: JCP" in env.go()[0] and env.ia.asked == []


def test_titulo_ambiguo_le_o_anuncio(env):
    env.cvm.add(rep())
    env.cvm.announce("Calendário", tipo="Calendário de Eventos Corporativos")
    env.cvm.announce("Dividendos/Juros sobre Capital Próprio")
    env.ia.kind = "dividendo"
    assert "Tipo: dividendo" in env.go()[0] and env.ia.asked == [("a2", 0.38)]


def test_ia_le_no_maximo_2_e_pode_nao_saber(env):
    env.cvm.add(rep())
    for _ in range(4):
        env.cvm.announce("Dividendos/Juros sobre Capital Próprio")
    assert "Tipo não informado" in env.go()[0] and len(env.ia.asked) == 2


def test_provento_que_nao_sera_avisado_nao_usa_ia(env):
    env.cvm.add(rep(0.1))
    env.cvm.announce("Dividendos/Juros sobre Capital Próprio")
    env.go()
    assert env.ia.asked == []


def test_anuncio_de_dias_antes_do_relatorio(env):
    env.cvm.add(rep(aprov=date(2026, 12, 18)))
    env.cvm.announce("Dividendos", at=em(17, 18))            # antes da aprovação: outro provento
    env.cvm.announce("Juros sobre capital próprio", at=em(18, 18))
    assert "Tipo: JCP" in env.go()[0]


def test_aviso_a_debenturistas_nao_e_lido(env):
    env.cvm.add(rep())
    env.cvm.announce("Pagamento de juros/remuneração", tipo="Aviso aos Debenturistas")
    env.go()
    assert env.ia.asked == []


def test_relatorio_com_mais_de_72h_nao_e_processado(env):
    env.cvm.add(rep(), at=em(22, 11))
    assert env.go(em(25, 11, 10)) == [] and env.cvm.downloads == []


# --- robustez ---

def test_cvm_fora_do_ar_ainda_acompanha_o_alvo(env):
    env.cvm.add(rep())
    env.go()
    env.cvm.fail, env.q.prices = True, {"ABCD3": 10.4}
    assert primeira(env.go(em(23, 11))) == ["🎯 ABCD3 atingiu o alvo: +4,0% desde o aviso"]


def test_orcamento_de_tempo(env):
    env.cvm.add(rep())
    env.cvm.add(rep(pid="2", WXYZ3=0.38), code="2")
    clock = lento(env)
    assert len(env.go(clock=clock)) == 1 and len(env.cvm.downloads) == 1
    assert len(env.go(TER + timedelta(minutes=10), clock=clock)) == 1


def lento(env, segundos=60):
    """Relógio que só anda com os downloads."""
    return lambda: segundos * len(env.cvm.downloads)


def test_downloads_lentos_nao_bloqueiam_a_venda(env):
    env.cvm.add(rep())
    env.go()
    for i in range(3):
        env.cvm.add(SourceError("x"), at=em(23, 10), code=str(i + 5))
    env.q.prices = {"ABCD3": 10.4}
    assert primeira(env.go(em(23, 11), clock=lento(env)))[0].startswith("🎯 ABCD3")


def test_relatorio_novo_passa_na_frente_das_novas_tentativas(env):
    for i in range(2):
        env.cvm.add(SourceError("x"), code=str(i + 5))
    clock = lento(env)
    env.go(clock=clock)
    env.go(TER + timedelta(minutes=10), clock=clock)
    env.cvm.add(rep(), at=TER + timedelta(minutes=15))
    assert len(env.go(TER + timedelta(minutes=20), clock=clock)) == 1


def test_novas_tentativas_se_revezam(env):
    ids = [env.cvm.add(SourceError("x"), code=str(i + 5)) for i in range(2)]
    for i in range(4):
        env.go(TER + timedelta(minutes=10 * i), clock=lento(env))
    assert env.cvm.downloads == ids * 2


def test_data_corrigida_de_um_so_relatorio_separa_o_provento(env):
    env.cvm.add(rep(0.3))
    env.cvm.add(rep(0.3, pid="2"))
    env.go()
    env.cvm.add(rep(0.3, pid="2", versao=2, com=date(2026, 12, 30)), at=em(23, 10))
    sent = env.go(em(23, 11))
    assert len(sent) == 2
    assert "Valor: R$ 0,60 → R$ 0,30" in sent[0] and "Data com" not in sent[0]
    assert sent[1].startswith("💰 ABCD3 · provento de R$ 0,30") and "Comprar até: 30/12" in sent[1]
    assert primeira(env.go(em(28, 10)))[0].startswith("⏰") and primeira(env.go(em(30, 10)))[0].startswith("⏰")


def test_uma_classe_sem_cotacao_nao_bloqueia_a_outra(env):
    env.cvm.add(rep(ABCD3=0.38, ABCD4=0.38))
    env.q.prices = {"ABCD3": QuoteError("x")}
    assert env.go() == [] and env.go(TER + timedelta(minutes=10)) == []     # espera a cotação voltar
    assert primeira(env.go(TER + timedelta(minutes=20))) == ["💰 ABCD4 · provento de R$ 0,38 (3,8%)"]


def test_provento_que_nunca_teve_cotacao_e_avisado_uma_vez(env):
    env.cvm.add(rep())
    env.q.prices = {"ABCD3": QuoteError("x")}
    for i in range(4):
        assert env.go(TER + timedelta(minutes=10 * i)) == []
    sent = env.go(em(23, 11, 30))
    assert len(sent) == 1 and sent[0].startswith("⚠️ Radar: não consegui a cotação de ABCD3")
    assert "R$ 0,38" in sent[0] and "28/12" in sent[0] and "https://exemplo/r0" in sent[0]
    assert env.go(em(23, 11, 40)) == []


def test_lembrete_sai_sem_percentual_se_nao_houver_cotacao(env):
    env.cvm.add(rep())
    env.go()
    env.q.prices = {"ABCD3": QuoteError("x")}
    assert env.go(em(28, 10, 30)) == []
    assert primeira(env.go(em(28, 11, 0))) == ["⏰ ABCD3: hoje é a data com"]
    assert env.go(em(28, 11, 10)) == []


def test_lembrete_e_reenviado_no_mesmo_dia(env):
    env.cvm.add(rep())
    env.go()
    for m in (0, 10, 20):
        env.go(em(28, 10, m), FakeSender(fail_containing="⏰"))
    assert env.go(em(28, 10, 40)) == []
    assert len(env.go(em(28, 10, 50))) == 1


@pytest.mark.parametrize("splits,preco", [((date(2026, 12, 23),), 100.0), ((date(2026, 12, 23),), 5.0), ((), 100.0)])
def test_desdobramento_depois_do_aviso_nao_vira_alvo(env, splits, preco):
    env.cvm.add(rep())
    env.go()
    env.q.prices, env.q.splits = {"ABCD3": preco}, splits
    assert env.go(em(23, 11)) == []
    sent = env.go(em(28, 10))
    assert primeira(sent) == ["⏰ ABCD3: hoje é a data com"] and "desdobramento ou grupamento" in sent[0]


def test_correcao_mostra_todas_as_classes_e_o_novo_alvo(env):
    env.cvm.add(rep(ABCD3=0.38, ABCD4=0.38))
    env.q.volume = {"ABCD3": 600_000, "ABCD4": 900_000}
    env.go()
    env.cvm.add(rep(versao=2, ABCD3=0.3, ABCD4=0.38), at=TER + timedelta(minutes=5))
    sent = env.go(TER + timedelta(minutes=10))
    assert len(sent) == 1 and "ABCD3: R$ 0,38 → R$ 0,30 · novo alvo (+3,0%): R$ 10,30" in sent[0]
    assert sent[0].startswith("✏️ ABCD3, ABCD4: ") and "\nABCD4:" not in sent[0]


def test_classe_acompanhada_retirada_passa_a_acompanhar_a_outra(env):
    env.cvm.add(rep(ABCD3=0.38, ABCD4=0.38))
    env.go()
    env.cvm.add(rep(versao=2, ABCD4=0.38), at=TER + timedelta(minutes=5))
    env.go(TER + timedelta(minutes=10))
    env.q.prices = {"ABCD4": 10.4}
    assert primeira(env.go(em(23, 11))) == ["🎯 ABCD4 atingiu o alvo: +4,0% desde o aviso"]


def test_limpeza_60_dias_apos_a_data_com(env):
    env.cvm.add(rep())
    env.go()
    assert env.state["groups"] and env.state["proventos"]
    env.go(datetime(2027, 3, 1, 11, tzinfo=TZ))
    assert not env.state["groups"] and not env.state["proventos"]


def _env_vars(tmp_path):
    return {"TICKERS": "PETR4", "ANTHROPIC_API_KEY": "k", "CALLMEBOT_PHONE": "55", "CALLMEBOT_APIKEY": "a",
            "STATE_SALT": "sal", "STATE_PATH": str(tmp_path / "state.json")}


def test_main_roda_o_radar_por_ultimo_e_isola_erros(tmp_path, capsys):
    run_once(cfg(tmp_path), FakeCvm(), FakeSummarizer(), FakeSender(), TER)
    s, vistos = FakeSender(), []

    def quebra(c, cvm, quotes, summarizer, sender, now):
        vistos.append(len(sender.sent))
        raise ValueError("PETR4 segredo")
    deps = dict(make_deps=lambda c: (FakeCvm([doc()]), FakeSummarizer(), s), now=TER,
                make_alert_deps=lambda c: (_SemQueda(), Vlmo()))
    assert main(_env_vars(tmp_path), radar=quebra, **deps) == 1
    assert vistos == [len(s.sent)] and any(m.startswith("📢 PETR4") for m in s.sent)
    out = capsys.readouterr()
    assert "ValueError" in out.out and "PETR4" not in out.out + out.err


class _SemQueda:
    def get_quote(self, t):
        return Quote(t, 100.0, 100.0, em(21, 18), 100.0, 100.0)


def test_provento_retirado_encerra_o_acompanhamento(env):
    env.cvm.add(rep(ABCD3=0.38))
    env.go()
    env.cvm.add(rep(versao=2, WXYZ3=0.01), at=TER + timedelta(minutes=5))
    sent = env.go(TER + timedelta(minutes=10))
    assert len(sent) == 1 and "Valor: R$ 0,38 → sem provento" in sent[0]
    assert env.go(em(23, 11)) == [] and env.go(em(28, 11)) == []


def test_versao_nova_com_outro_numero_prefere_a_mesma_data_com(env):
    env.cvm.add(rep(0.3))
    env.cvm.add(rep(0.31, pid="2", com=date(2026, 12, 30)))
    env.go()
    env.cvm.add(rep(0.31, pid="3", versao=2), at=em(23, 10))
    sent = env.go(em(23, 11))
    assert len(sent) == 1 and "Valor: R$ 0,30 → R$ 0,31" in sent[0] and "Data com" not in sent[0]
