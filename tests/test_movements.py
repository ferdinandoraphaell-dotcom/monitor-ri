import csv
import io
import zipfile
from datetime import date

import pytest
import requests
import responses

from monitor_ri.cvm import SourceError
from monitor_ri.movements import VLMO_URL, Totals, VlmoClient

FORM_COLS = ["CNPJ_Companhia", "Nome_Companhia", "Data_Referencia", "Versao", "Codigo_CVM", "Categoria", "Tipo",
             "Data_Entrega", "Tipo_Apresentacao", "Motivo_Reapresentacao", "Protocolo_Entrega", "Link_Download"]
ROW_COLS = ["CNPJ_Companhia", "Nome_Companhia", "Data_Referencia", "Versao", "Tipo_Empresa", "Empresa", "Tipo_Cargo",
            "Tipo_Movimentacao", "Descricao_Movimentacao", "Tipo_Operacao", "Tipo_Ativo",
            "Caracteristica_Valor_Mobiliario", "Intermediario", "Data_Movimentacao", "Quantidade", "Preco_Unitario",
            "Volume"]
CONTROLADOR, CONSELHO, DIRETOR = ("Controlador ou Vinculado", "Conselho de Administração ou Vinculado",
                                  "Diretor ou Vinculado")
HOJE = date(2026, 12, 22)


def form(month, versao="1", code="9512"):
    return {"CNPJ_Companhia": "00", "Data_Referencia": f"{month}-01", "Versao": versao, "Codigo_CVM": code,
            "Link_Download": f"https://exemplo/{month}/v{versao}"}


def row(month, tipo="Venda à vista", qtd=100, preco=10, cargo=CONTROLADOR, versao="1", empresa="Companhia",
        ativo="Ações", op=None):
    return {"CNPJ_Companhia": "00", "Data_Referencia": f"{month}-01", "Versao": versao, "Tipo_Empresa": empresa,
            "Tipo_Cargo": cargo, "Tipo_Movimentacao": tipo, "Tipo_Ativo": ativo,
            "Tipo_Operacao": op or ("Débito" if tipo.startswith(("Venda", "Outras Saídas")) else "Crédito"),
            "Quantidade": f"{qtd}.0000", "Volume": f"{qtd * preco}.0000"}


def _csv(cols, rows):
    out = io.StringIO()
    w = csv.DictWriter(out, cols, delimiter=";", restval="", lineterminator="\r\n")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode("latin-1")


def make_zip(year, forms, rows):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"vlmo_cia_aberta_{year}.csv", _csv(FORM_COLS, forms))
        z.writestr(f"vlmo_cia_aberta_con_{year}.csv", _csv(ROW_COLS, rows))
    return buf.getvalue()


def load(forms=(), rows=(), old=((), ()), today=HOJE, older=((), ())):
    with responses.RequestsMock() as rm:
        rm.get(VLMO_URL.format(year=today.year), body=make_zip(today.year, forms, rows))
        rm.get(VLMO_URL.format(year=today.year - 1), body=make_zip(today.year - 1, *old))
        rm.get(VLMO_URL.format(year=today.year - 2), body=make_zip(today.year - 2, *older))
        return VlmoClient().load(today)


def test_soma_por_grupo():
    m = load([form("2026-11")], [row("2026-11"), row("2026-11", qtd=50, preco=12),
                                 row("2026-11", "Compra à vista", 7, cargo=DIRETOR)]).movements("9512")
    assert m.totals == {"Controladores": Totals(sold=150, sold_value=1600.0), "Conselho": Totals(),
                        "Diretoria": Totals(bought=7, bought_value=70.0)}
    assert (m.last_month, m.last_trade_month, m.form_url) == ("2026-11", "2026-11", "https://exemplo/2026-11/v1")


def test_usa_so_a_versao_mais_recente():
    m = load([form("2026-11"), form("2026-11", "2")],
             [row("2026-11"), row("2026-11", versao="2")]).movements("9512")
    assert m.totals["Controladores"].sold == 100 and m.form_url.endswith("v2")


def test_versao_10_e_maior_que_9():
    m = load([form("2026-11", "9"), form("2026-11", "10")],
             [row("2026-11", versao="9"), row("2026-11", qtd=5, versao="10")]).movements("9512")
    assert m.totals["Controladores"].sold == 5


def test_versao_nova_sem_linhas_usa_a_anterior():
    m = load([form("2026-11"), form("2026-11", "2")], [row("2026-11")]).movements("9512")
    assert m.totals["Controladores"].sold == 100


def test_ignora_o_que_nao_e_acao_da_companhia():
    m = load([form("2026-11")], [
        row("2026-11", qtd=1), row("2026-11", qtd=2, ativo="Units"),
        row("2026-11", empresa="Controladora"), row("2026-11", empresa="Controlada"),
        row("2026-11", ativo="Debêntures"), row("2026-11", ativo="Opção de Compra"),
        row("2026-11", cargo="Conselho Fiscal ou Vinculado"), row("2026-11", cargo="")]).movements("9512")
    assert m.totals["Controladores"].sold == 3
    assert m.totals["Conselho"] == Totals()


def test_outras_entradas_e_saidas_separadas():
    m = load([form("2026-10"), form("2026-11")], [
        row("2026-10"),
        row("2026-11", "Outras Saídas", 500), row("2026-11", "Ações de plano de remuneração", 30, cargo=CONSELHO),
        row("2026-11", "Saldo Inicial", 9999), row("2026-11", "Contratação de empréstimo (locador)", 70, op="Débito"),
    ]).movements("9512")
    assert (m.other_in, m.other_out, m.totals["Controladores"].sold) == (30, 500, 100)
    assert m.last_trade_month == "2026-10"


def test_sem_negociacao():
    m = load([form("2026-11")], [row("2026-11", "Saldo Inicial")]).movements("9512")
    assert m.last_trade_month is None and all(t == Totals() for t in m.totals.values())


def test_janela_de_12_meses_cruza_o_ano():
    m = load([form("2026-11")], [row("2026-11", qtd=1)],
             old=([form("2025-11"), form("2025-12")], [row("2025-11", qtd=100), row("2025-12", qtd=10)]))
    a = m.movements("9512")
    assert (a.first_month, a.last_month, a.totals["Controladores"].sold) == ("2025-12", "2026-11", 11)
    assert m.movements("9512", months=1).totals["Controladores"].sold == 1
    assert m.movements("9512", months=1).first_month == "2026-11"


def test_codigo_cvm_com_zeros():
    assert load([form("2026-11", code="009512")], [row("2026-11")]).movements("9512") is not None


def test_empresa_sem_formulario():
    assert load([form("2026-11")], [row("2026-11")]).movements("1") is None


def test_ano_corrente_ainda_sem_arquivo():
    hoje = date(2027, 1, 5)
    with responses.RequestsMock() as rm:
        rm.get(VLMO_URL.format(year=2027), status=404)
        rm.get(VLMO_URL.format(year=2026), body=make_zip(2026, [form("2026-11")], [row("2026-11")]))
        rm.get(VLMO_URL.format(year=2025), status=404)
        assert VlmoClient().load(hoje).movements("9512").last_month == "2026-11"


def test_nenhum_ano_com_arquivo_e_erro():
    with responses.RequestsMock() as rm:
        rm.get(VLMO_URL.format(year=2026), status=404)
        rm.get(VLMO_URL.format(year=2025), status=404)
        rm.get(VLMO_URL.format(year=2024), status=404)
        with pytest.raises(SourceError):
            VlmoClient().load(HOJE)


@pytest.mark.parametrize("kw", [{"body": b"lixo"}, {"status": 500}, {"body": requests.Timeout("https://x")}])
def test_falha_da_fonte_sem_url_na_mensagem(kw):
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rm:
        rm.get(VLMO_URL.format(year=2026), **kw)
        rm.get(VLMO_URL.format(year=2025), **kw)
        with pytest.raises(SourceError) as e:
            VlmoClient().load(HOJE)
    assert "http" not in str(e.value)


def test_em_janeiro_a_janela_inclui_dezembro_de_dois_anos_antes():
    m = load(old=([form("2026-11")], [row("2026-11", qtd=1)]), older=([form("2025-12")], [row("2025-12", qtd=10)]),
             today=date(2027, 1, 5)).movements("9512")
    assert (m.first_month, m.last_month, m.totals["Controladores"].sold) == ("2025-12", "2026-11", 11)


@pytest.mark.parametrize("estrago", [{"Quantidade": "abc"}, {"Quantidade": None}, {"Tipo_Movimentacao": None}])
def test_linha_malformada_vira_erro_de_fonte(estrago):
    dados = load([form("2026-11")], [row("2026-11")])
    for linhas in dados._rows.values():
        for r in linhas:
            for k, v in estrago.items():
                if v is None:
                    del r[k]
                else:
                    r[k] = v
    with pytest.raises(SourceError):
        dados.movements("9512")
