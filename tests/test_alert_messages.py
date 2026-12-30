from dataclasses import replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from monitor_ri.alert_messages import (format_alerts_failure, format_drop, format_monthly, format_quote_not_found,
                                       money)
from monitor_ri.message import MAX_LEN
from monitor_ri.movements import Movements, Totals
from monitor_ri.quotes import Drop, Quote

QUOTE = Quote("ABCD3", 10.0, 9.5, datetime(2026, 12, 22, 11, 20, tzinfo=ZoneInfo("America/Sao_Paulo")), 10.44, 10.59)
DROP = Drop(QUOTE, 10.0, -4.2, -5.6, False)
MOV = Movements("2025-12", "2026-11",
                {"Controladores": Totals(50_000, 500_000.0, 1_000_000, 10_000_000.0), "Conselho": Totals(),
                 "Diretoria": Totals(0, 0.0, 5_000, 50_000.0)}, "2026-10", 0, 0, "https://exemplo/form")
NADA = {g: Totals() for g in ("Controladores", "Conselho", "Diretoria")}


def test_queda_completa():
    assert format_drop(DROP, MOV) == """📉 ABCD3 · -4,2% hoje · -5,6% em 2 pregões
R$ 10,00 às 11:20

Negociações no mercado, dez/25 a nov/26:
• Controladores: venderam 1.000.000 (R$ 10,0 mi), compraram 50.000 (R$ 500 mil)
• Conselho: sem negociações
• Diretoria: venderam 5.000 (R$ 50 mil)
Último mês com negociação: out/26

⚠️ Dados até nov/26; não incluem os meses seguintes.
📄 Formulário: https://exemplo/form"""


def test_queda_final_mostra_minima_e_ultimo():
    q = replace(QUOTE, price=9.9)
    assert format_drop(Drop(q, 9.5, -9.0, -10.3, True), MOV).splitlines()[1] == (
        "Mínima do dia: R$ 9,50 · último preço: R$ 9,90")


def test_variacao_positiva_em_2_pregoes():
    assert "-4,2% hoje · +1,0% em 2 pregões" in format_drop(replace(DROP, two_day_pct=1.0), MOV)


def test_sem_movimentacoes_disponiveis():
    assert format_drop(DROP, None) == ("📉 ABCD3 · -4,2% hoje · -5,6% em 2 pregões\nR$ 10,00 às 11:20\n\n"
                                       "Movimentações indisponíveis no momento.")


def test_nenhuma_negociacao_omite_ultimo_mes():
    assert "Último mês" not in format_drop(DROP, replace(MOV, totals=NADA, last_trade_month=None))


def test_outras_movimentacoes_so_quando_existem():
    assert "Outras entradas" not in format_drop(DROP, MOV)
    assert "Outras entradas: 500 · outras saídas: 0 (transferências, planos etc.)" in format_drop(
        DROP, replace(MOV, other_in=500))


def test_provento_e_desdobramento():
    q = replace(QUOTE, dividends=((date(2026, 12, 22), 1.187),), splits=(date(2026, 12, 21),))
    linhas = format_drop(replace(DROP, quote=q, day_pct=8.1, two_day_pct=6.3), MOV).splitlines()
    assert linhas[0] == "📉 ABCD3 · +8,1% hoje · +6,3% em 2 pregões"
    assert linhas[2:4] == ["ℹ️ Já descontado o provento de 22/12: R$ 1,19 por ação.",
                           "Sem descontar: -4,2% hoje · -5,6% em 2 pregões"]
    assert "⚠️ Houve desdobramento ou grupamento em 21/12; a variação pode estar distorcida." in linhas


def test_dois_proventos_uma_so_comparacao():
    q = replace(QUOTE, dividends=((date(2026, 12, 21), 0.1), (date(2026, 12, 22), 0.2)))
    texto = format_drop(replace(DROP, quote=q), MOV)
    assert texto.count("Já descontado o provento") == 2 and texto.count("Sem descontar") == 1


def test_sem_provento_nao_mostra_comparacao():
    assert "Sem descontar" not in format_drop(DROP, MOV)


@pytest.mark.parametrize("v,texto", [(850, "R$ 850"), (50_000, "R$ 50 mil"), (4_207_308.97, "R$ 4,2 mi"),
                                     (1_300_000_000, "R$ 1,3 bi"), (999_999, "R$ 1,0 mi"), (999.9, "R$ 1 mil")])
def test_valores(v, texto):
    assert money(v) == texto


def test_mensal():
    vende = replace(MOV, first_month="2026-11")
    parado = replace(vende, totals=NADA)
    assert format_monthly("2026-11", [("ABCD3", vende), ("EFGH3", parado), ("IJKL4", parado)], False) == [
        """📊 Negociações de nov/26

ABCD3
• Controladores: venderam 1.000.000 (R$ 10,0 mi), compraram 50.000 (R$ 500 mil)
• Diretoria: venderam 5.000 (R$ 50 mil)

Sem negociações: EFGH3, IJKL4"""]
    assert format_monthly("2026-11", [("EFGH3", parado)], True) == [
        "📊 Negociações de nov/26 · complemento\n\nSem negociações: EFGH3"]


def test_mensal_longo_divide_sem_perder_nem_partir():
    msgs = format_monthly("2026-11", [(f"AB{i:02d}3", MOV) for i in range(40)], False)
    assert len(msgs) > 1 and all(len(m) <= MAX_LEN and m.startswith("📊 Negociações de nov/26") for m in msgs)
    blocos = [b for m in msgs for b in m.split("\n\n")[1:]]
    assert [b.splitlines()[0] for b in blocos] == [f"AB{i:02d}3" for i in range(40)]
    assert all(len(b.splitlines()) == 3 for b in blocos)


def test_falhas():
    assert format_quote_not_found(["XPTO3"]) == (
        "⚠️ Monitor RI: não encontrei cotação para XPTO3. Esses tickers ficam sem aviso de queda.")
    assert format_alerts_failure() == ("⚠️ Monitor RI: hoje não consegui concluir a checagem de quedas ou das "
                                       "negociações. Tento de novo no próximo dia útil.")
