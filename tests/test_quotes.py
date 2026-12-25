import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests
import responses

from monitor_ri.quotes import YAHOO_HISTORY_URL, YAHOO_URL, Quote, QuoteError, QuoteNotFound, YahooClient, find_drop

TZ = ZoneInfo("America/Sao_Paulo")
FIXTURE = Path(__file__).parent / "fixtures" / "yahoo_PETR4.json"


def q(price=100.0, low=None, prev=100.0, prev2=100.0):
    return Quote("ABCD3", price, low or price, datetime(2026, 12, 22, 11, 20, tzinfo=TZ), prev, prev2)


@pytest.mark.parametrize("quote,avisa", [
    (q(price=96.0), True),
    (q(price=96.01), False),
    (q(price=95.0, prev=97.0), True),
    (q(price=95.1, prev=97.0), False),
    (q(price=110.0), False),
])
def test_limites(quote, avisa):
    assert (find_drop(quote, 4.0, 5.0) is not None) is avisa


def test_final_usa_a_minima():
    recuperou = q(price=99.0, low=95.0)
    assert find_drop(recuperou, 4.0, 5.0) is None
    d = find_drop(recuperou, 4.0, 5.0, final=True)
    assert d.price == 95.0 and round(d.day_pct, 1) == -5.0 and d.final


def ts(d, h=10, m=0):
    return int(datetime(2026, 12, d, h, m, tzinfo=TZ).timestamp())


def payload(bars, at=None, price=9.0, low=8.5, events=None):
    return {"chart": {"error": None, "result": [{
        "meta": {"regularMarketPrice": price, "regularMarketDayLow": low, "regularMarketTime": at or ts(22, 11, 20)},
        "timestamp": [t for t, _ in bars], "events": events or {},
        "indicators": {"quote": [{"close": [c for _, c in bars]}]}}]}}


def fetch(body, status=200):
    with responses.RequestsMock() as rm:
        rm.get(YAHOO_URL.format(ticker="ABCD3"), json=body, status=status)
        return YahooClient().get_quote("ABCD3")


ANTERIORES = [(ts(17), 12.0), (ts(18), 11.0), (ts(21), 10.0)]


@pytest.mark.parametrize("bars", [ANTERIORES, ANTERIORES + [(ts(22), 9.0)], ANTERIORES + [(ts(22, 11, 20), 9.0)]])
def test_fechamentos_ignoram_o_pregao_de_hoje(bars):
    r = fetch(payload(bars))
    assert (r.prev_close, r.prev2_close, r.price, r.low) == (10.0, 11.0, 9.0, 8.5)
    assert r.at == datetime(2026, 12, 22, 11, 20, tzinfo=TZ)


def test_barras_nulas_fora_da_comparacao_sao_ignoradas():
    r = fetch(payload([(ts(16), None), (ts(17), 12.0), (ts(21), 10.0), (ts(22), None)]))
    assert (r.prev_close, r.prev2_close) == (10.0, 12.0)


def test_eventos_so_da_janela():
    # prev2 é de 18/12: eventos valem de 19/12 (inclusive) até 22/12
    eventos = {"dividends": {str(ts(d)): {"amount": d / 10, "date": ts(d)} for d in (18, 21, 22)},
               "splits": {str(ts(d)): {"date": ts(d)} for d in (17, 22)}}
    r = fetch(payload(ANTERIORES, events=eventos))
    assert r.dividends == ((date(2026, 12, 21), 2.1), (date(2026, 12, 22), 2.2))
    assert r.splits == (date(2026, 12, 22),)


def test_resposta_real():
    with responses.RequestsMock() as rm:
        rm.get(YAHOO_URL.format(ticker="PETR4"), json=json.loads(FIXTURE.read_text(encoding="utf-8")))
        r = YahooClient().get_quote("PETR4")
    assert r.at.date() == date(2026, 12, 23)
    assert round(r.prev_close, 2) == 40.80 and round(r.prev2_close, 2) == 41.57


def test_404_e_ticker_inexistente():
    with pytest.raises(QuoteNotFound):
        fetch({"chart": {"result": None, "error": {"code": "Not Found"}}}, status=404)


@pytest.mark.parametrize("body,status", [
    ({}, 500), ({}, 200), ({"chart": {"result": []}}, 200), (payload([(ts(21), 10.0)]), 200),
    (payload(ANTERIORES, price=None), 200),
])
def test_resposta_ruim_e_erro_sem_dados(body, status):
    with pytest.raises(QuoteError) as e:
        fetch(body, status)
    assert not isinstance(e.value, QuoteNotFound)
    assert "ABCD3" not in str(e.value) and "http" not in str(e.value)


def test_falha_de_rede():
    with responses.RequestsMock() as rm:
        rm.get(YAHOO_URL.format(ticker="ABCD3"), body=requests.Timeout("ABCD3 https://x"))
        with pytest.raises(QuoteError) as e:
            YahooClient().get_quote("ABCD3")
    assert "ABCD3" not in str(e.value)


@pytest.mark.parametrize("bars", [
    [(ts(17), 12.0), (ts(18), 10.0), (ts(21), None)],
    [(ts(17), 12.0), (ts(18), None), (ts(21), 10.0)],
])
def test_fechamento_recente_vazio_e_erro(bars):
    with pytest.raises(QuoteError):
        fetch(payload(bars))


def fetch_history(body, status=200):
    with responses.RequestsMock() as rm:
        rm.get(YAHOO_HISTORY_URL.format(ticker="ABCD3"), json=body, status=status)
        return YahooClient().get_history("ABCD3")


def with_volume(bars, **kw):
    p = payload([(t, c) for t, c, _ in bars], **kw)
    p["chart"]["result"][0]["indicators"]["quote"][0]["volume"] = [v for _, _, v in bars]
    return p


def test_historico():
    h = fetch_history(with_volume([(ts(18), 11.0, 100), (ts(21), None, None), (ts(22), 9.0, None)],
                                  events={"splits": {"x": {"date": ts(21)}}}))
    assert h.bars == ((date(2026, 12, 18), 11.0, 100), (date(2026, 12, 21), 0.0, 0), (date(2026, 12, 22), 9.0, 0))
    assert h.price == 9.0 and h.at.date() == date(2026, 12, 22) and h.splits == (date(2026, 12, 21),)


@pytest.mark.parametrize("status,erro", [(404, QuoteNotFound), (500, QuoteError)])
def test_historico_com_falha(status, erro):
    with pytest.raises(erro):
        fetch_history({}, status)
