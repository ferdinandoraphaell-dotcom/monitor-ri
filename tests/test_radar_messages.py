from dataclasses import replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from monitor_ri.message import MAX_LEN
from monitor_ri.proventos import Opportunity
from monitor_ri.radar_messages import (format_last_day, format_opportunity, format_target, format_unreadable,
                                       format_update, value_text)

NOW = datetime(2026, 12, 23, 11, 25, tzinfo=ZoneInfo("America/Sao_Paulo"))
OP = Opportunity("ABCD3", 0.5, 3.8, 13.2, NOW.replace(minute=20), 13.7016, 2.1, 9e6, False)
URL = "https://exemplo/doc"


def fmt(ops=(OP,), kind="JCP", last=date(2026, 12, 28), pay=date(2027, 1, 12), parc=False, now=NOW):
    return format_opportunity(list(ops), kind, last, pay, parc, URL, now)


def test_completa():
    assert fmt() == """💰 ABCD3 · provento de R$ 0,50 (3,8%)
Tipo: JCP · valor bruto, antes do imposto
Comprar até: 28/12 · Pagamento: 12/01

Preço: R$ 13,20 às 11:20
Desde 3 pregões antes do relatório: +2,1% (55% do provento)
Alvo (+3,8%): R$ 13,70

📄 Relatório: https://exemplo/doc"""


def test_tipo_desconhecido():
    assert fmt(kind=None).splitlines()[1] == "Tipo não informado no relatório · valor bruto"


def test_preco_que_nao_e_de_hoje():
    assert "Preço: R$ 13,20 (fechamento de 23/12)" in fmt(now=NOW.replace(day=26))


@pytest.mark.parametrize("alta,texto", [(-1.5, "-1,5%"), (0.0, "+0,0%")])
def test_sem_alta_nao_mostra_parte_do_provento(alta, texto):
    linha = fmt([replace(OP, prior_rise_pct=alta)]).splitlines()[5]
    assert linha == f"Desde 3 pregões antes do relatório: {texto}"


@pytest.mark.parametrize("pay,parc,texto", [
    (date(2027, 1, 12), True, "Pagamento: parcelado, 1ª em 12/01"), (None, False, "Pagamento: a definir"),
    (None, True, "Pagamento: parcelado, datas a definir"), (date(2027, 12, 31), False, "Pagamento: 31/12/2027")])
def test_pagamento(pay, parc, texto):
    assert fmt(pay=pay, parc=parc).splitlines()[2] == f"Comprar até: 28/12 · {texto}"


def test_duas_acoes():
    assert fmt([OP, replace(OP, ticker="ABCD4", pct=4.0, price=12.5, target=13.0)]) == """💰 ABCD3 · provento de R$ 0,50 (3,8%)
💰 ABCD4 · provento de R$ 0,50 (4,0%)
Tipo: JCP · valor bruto, antes do imposto
Comprar até: 28/12 · Pagamento: 12/01

ABCD3
Preço: R$ 13,20 às 11:20
Desde 3 pregões antes do relatório: +2,1% (55% do provento)
Alvo (+3,8%): R$ 13,70

ABCD4
Preço: R$ 12,50 às 11:20
Desde 3 pregões antes do relatório: +2,1% (52% do provento)
Alvo (+4,0%): R$ 13,00

📄 Relatório: https://exemplo/doc"""


def test_desdobramento():
    assert ("⚠️ Houve desdobramento ou grupamento recente; os percentuais podem estar distorcidos."
            in fmt([replace(OP, split=True)]))


def test_cabe_no_limite_com_quatro_classes():
    assert len(fmt([replace(OP, ticker=f"ABCD{i}", split=True) for i in (3, 5, 6, 11)])) <= MAX_LEN


@pytest.mark.parametrize("v,texto", [(0.5, "R$ 0,50"), (1234.5, "R$ 1.234,50"), (0.0214, "R$ 0,0214")])
def test_valor(v, texto):
    assert value_text(v) == texto


def test_venda():
    assert format_target("ABCD3", 3.9) == "🎯 ABCD3 atingiu o alvo: +3,9% desde o aviso"
    assert format_last_day("ABCD3", 1.2) == ("⏰ ABCD3: hoje é a data com · +1,2% desde o aviso\nQuem vender hoje não "
                                             "recebe o provento. Amanhã a ação costuma abrir descontada.")


def test_ultimo_dia_sem_percentual():
    assert format_last_day("ABCD3", None).splitlines()[0] == "⏰ ABCD3: hoje é a data com"
    assert "desdobramento" not in format_last_day("ABCD3", None)
    assert "desdobramento ou grupamento" in format_last_day("ABCD3", None, distorted=True)


def test_correcao_e_ilegivel():
    assert format_update("ABCD3", [("Data com", "28/12", "29/12"), ("Valor", "R$ 0,50", "R$ 0,55")], URL) == (
        "✏️ ABCD3: provento corrigido\nData com: 28/12 → 29/12\nValor: R$ 0,50 → R$ 0,55\n\n"
        "📄 Relatório: https://exemplo/doc")
    assert format_unreadable("EMPRESA S.A.", URL) == (
        "⚠️ Radar: EMPRESA S.A. publicou um provento que não consegui ler. Confira:\nhttps://exemplo/doc")
