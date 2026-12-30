from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from monitor_ri.proventos import (Item, ReportError, can_still_buy, evaluate, kind_from_titles, parse_report,
                                  parse_text, ticker_from_isin)
from monitor_ri.quotes import History, QuoteError

FIX = Path(__file__).parent / "fixtures" / "proventos"
TZ = ZoneInfo("America/Sao_Paulo")
ENTREGA = datetime(2026, 12, 17, 18, 0, tzinfo=TZ)


def pdf(name):
    return parse_report((FIX / f"{name}.pdf").read_bytes(), ENTREGA)


def test_duas_classes():
    r = pdf("duas_classes")
    assert r.last_day == date(2026, 12, 22) and (r.provento_id, r.version) == ("1602305", 1)
    assert r.items == (Item("BMEB3", 1.3076, date(2027, 1, 13), False),
                       Item("BMEB4", 1.438359, date(2027, 1, 13), False))


def test_parcelado():
    r = pdf("parcelado")
    assert r.items == (Item("B3SA3", 0.2965383, date(2026, 1, 12), True),
                       Item("B3SA3", 0.08214111, date(2026, 1, 12), False))


def test_unit():
    assert [(i.ticker, i.value) for i in pdf("unit").items] == [("ALUP3", 0.1), ("ALUP4", 0.1), ("ALUP11", 0.3)]


def text(itens, versao=1, ipe="10/12/2026", parcelas=""):
    return (f"Provento\nDenominação Social Protocolo IPE\nEMPRESA {ipe}  000000IPE101220260000000000-00  Aviso\n"
            f"Data Aprovação Ultimo dia de negociação com Direitos\n10/12/2026 28/12/2026\n"
            f"Protocolo Provento Versão Data Envio\n123 {versao} 17/12/2026\nCódigo ISIN Valor Bruto \n(R$/Unidade)\n"
            f"Data \nPagamento\n{itens}\nParcelamento\nDia de Pagamento das Parcelas Valor Bruto (R$/Unidade)\n{parcelas}")


SIMPLES = "BRABCDACN\nOR0\n0,5000000000\n0\n3º Trimestre 2026 Não A Vista 12/01/2027"


def test_anuncio_da_versao_1_e_a_entrega_e_das_outras_e_o_protocolo_ipe():
    assert parse_text(text(SIMPLES), ENTREGA).announced == date(2026, 12, 17)
    assert parse_text(text(SIMPLES, versao=3), ENTREGA).announced == date(2026, 12, 10)


@pytest.mark.parametrize("valor,esperado", [("0,5000000000\n0", 0.5), ("20,000000000\n00", 20.0),
                                            ("259,96621900\n000", 259.966219), ("1.234,5000000\n0000", 1234.5)])
def test_valor_quebrado_em_qualquer_ponto(valor, esperado):
    itens = f"BRABCDAC\nNOR0\n{valor}\n3º Trimestre 2026 Não A Vista"
    assert parse_text(text(itens), ENTREGA).items == (Item("ABCD3", esperado, None, False),)


def test_parcelas_de_duas_classes_somadas():
    itens = "\n".join(f"BRABCDACN\n{c}\n0,{v}0000000\n00\nAnual 2026 Não Parcelado" for c, v in (("OR0", 40), ("PR7", 44)))
    parcelas = "10/01/2027 0.20000000000\n10/07/2027 0.20000000000\n10/01/2027 0.22000000000\n10/07/2027 0.22000000000"
    assert [i.value for i in parse_text(text(itens, parcelas=parcelas), ENTREGA).items] == [0.4, 0.44]


@pytest.mark.parametrize("parcelas", ["", "10/01/2027 0.10000000000"])
def test_parcelas_que_nao_batem_sao_erro(parcelas):
    itens = "BRABCDACN\nOR0\n0,4000000000\n0\nAnual 2026 Não Parcelado"
    with pytest.raises(ReportError):
        parse_text(text(itens, parcelas=parcelas), ENTREGA)


def test_item_de_acao_ilegivel_e_erro():
    with pytest.raises(ReportError):  # não pode somar só a parte que conseguiu ler
        parse_text(text(SIMPLES + "\nBRABCDACN\nPR7\nvalor a definir Anual 2026 Não A Vista"), ENTREGA)


def test_so_bdr_nao_tem_itens():
    assert parse_text(text("BRABCDBDR\n004\n0,5000000000\n0\nAnual 2026 Não A Vista 12/01/2027"), ENTREGA).items == ()


@pytest.mark.parametrize("dados", [b"<!DOCTYPE html>", b"%PDF-1.4 quebrado", (FIX / "fora_do_modelo.pdf").read_bytes()])
def test_ilegivel_sem_detalhes_na_mensagem(dados):
    with pytest.raises(ReportError) as e:
        parse_report(dados, ENTREGA)
    assert "PANAT" not in str(e.value) and "http" not in str(e.value)


@pytest.mark.parametrize("isin,ticker", [
    ("BRABCDACNOR0", "ABCD3"), ("BRABCDACNPR7", "ABCD4"), ("BRABCDACNPA3", "ABCD5"), ("BRABCDACNPB1", "ABCD6"),
    ("BRABCDACNPC9", "ABCD7"), ("BRABCDCDAM15", "ABCD11"), ("BRABCDUNT006", "ABCD11"), ("BRABCDBDR004", None), ("BRABCDDBS077", None),
    ("BRABCDA05OR2", None)])
def test_ticker_do_isin(isin, ticker):
    assert ticker_from_isin(isin) == ticker


# --- avaliação ---

ANUNCIO = date(2026, 12, 17)


def hist(closes=(9.0, 9.5, 9.8, 10.0), price=10.2, volume=1_000_000, depois=((ANUNCIO, 10.1),), splits=()):
    antes = [9.0] * (60 - len(closes)) + list(closes)
    bars = [(ANUNCIO - timedelta(days=60 - i), c, volume) for i, c in enumerate(antes)]
    return History("ABCD3", price, datetime(2026, 12, 18, 11, 20, tzinfo=TZ),
                   tuple(bars + [(d, c, volume) for d, c in depois]), splits)


def test_percentual_e_alvo_usam_fechamento_antes_do_anuncio():
    o = evaluate("ABCD3", 0.38, ANUNCIO, hist())
    assert round(o.pct, 6) == 3.8 and round(o.target, 4) == 10.5876 and o.price == 10.2


def test_alta_desde_3_pregoes_antes():
    assert round(evaluate("ABCD3", 0.38, ANUNCIO, hist()).prior_rise_pct, 2) == 7.37  # 10,20 / 9,50


def test_giro_e_mediana():
    h = hist()
    pico = h.bars[:-3] + ((h.bars[-3][0], 9.8, 10**12),) + h.bars[-2:]
    o = evaluate("ABCD3", 0.38, ANUNCIO, History(h.ticker, h.price, h.at, pico, ()))
    assert 9_000_000 <= o.turnover <= 9_800_000


def test_menos_de_20_pregoes_e_erro():
    h = hist()
    with pytest.raises(QuoteError):
        evaluate("ABCD3", 0.38, ANUNCIO, History(h.ticker, h.price, h.at, h.bars[-15:], ()))


@pytest.mark.parametrize("dia,esperado", [(ANUNCIO, True), (ANUNCIO - timedelta(days=30), False)])
def test_desdobramento_so_na_janela(dia, esperado):
    assert evaluate("ABCD3", 0.38, ANUNCIO, hist(splits=(dia,))).split is esperado


@pytest.mark.parametrize("dia,hora,esperado", [(22, (16, 29), True), (22, (16, 30), False), (23, (23, 0), True),
                                               (21, (10, 0), False)])
def test_ainda_da_para_comprar(dia, hora, esperado):
    assert can_still_buy(date(2026, 12, dia), datetime(2026, 12, 22, *hora, tzinfo=TZ)) is esperado


@pytest.mark.parametrize("titulos,tipo", [
    (["Pagamento de Dividendos"], "dividendo"), (["Deliberação de JCP"], "JCP"), (["Destinação de JSCP"], "JCP"),
    (["Distribuição de Juros Sobre Capital Próprio"], "JCP"), (["Juros sobre o Capital Próprio"], "JCP"),
    (["Dividendos/Juros sobre Capital Próprio"], None), (["Pagamento de Dividendos", "Deliberação de JCP"], None),
    (["Aviso aos Acionistas"], None), ([], None)])
def test_tipo_pelos_titulos(titulos, tipo):
    assert kind_from_titles(titulos) == tipo
