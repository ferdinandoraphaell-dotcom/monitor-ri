import base64
import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import responses

from helpers import company
from monitor_ri.config import DEFAULT_DOC_TYPES
from monitor_ri.cvm import B3_URL, RAD_URL, CvmClient, SourceError

FIX = Path(__file__).parent / "fixtures"
TZ = ZoneInfo("America/Sao_Paulo")
SINCE = datetime(2026, 12, 11, 0, 0, tzinfo=TZ)
UNTIL = datetime(2026, 12, 12, 7, 0, tzinfo=TZ)
B3SA = company(("B3SA3",), "B3 S.A. - BRASIL. BOLSA. BALCÃO", "21610")
SBSP = company(("SBSP3",), "CIA SANEAMENTO BASICO EST SAO PAULO", "14443")


def _b3_callback(request):
    q = json.loads(base64.b64decode(request.url.rsplit("/", 1)[1]))
    f = FIX / f"b3_{q['company']}.json"
    body = f.read_text(encoding="utf-8") if f.exists() else '{"page":{"totalRecords":0},"results":[]}'
    return 200, {}, body


@pytest.fixture
def cvm_mock():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rs:
        rs.add_callback(responses.GET, re.compile(re.escape(B3_URL) + ".*"), callback=_b3_callback)
        rs.post(RAD_URL, body=(FIX / "lista_raw.json").read_text(encoding="utf-8"))
        rs.get(re.compile(r"https://www\.rad\.cvm\.gov\.br/ENET/frmDownloadDocumento\.aspx.*"),
               body=(FIX / "documento.pdf").read_bytes())
        yield rs


def test_resolve_agrupa_mesma_empresa(cvm_mock):
    companies, unknown = CvmClient().resolve_tickers(["PETR3", "PETR4", "HGLG11", "ITUB4"])
    assert [(c.label, c.cvm_code) for c in companies] == [("PETR3/PETR4", "9512"), ("ITUB4", "19348")]
    assert companies[0].name == "PETROLEO BRASILEIRO S.A. PETROBRAS"
    assert unknown == ["HGLG11"]


def test_resolve_consulta_cada_raiz_uma_vez(cvm_mock):
    CvmClient().resolve_tickers(["PETR3", "PETR4"])
    assert sum(1 for c in cvm_mock.calls if c.request.url.startswith(B3_URL)) == 1


def test_lista_so_ativos_e_reapresentacao(cvm_mock):
    docs = CvmClient().list_documents([B3SA], DEFAULT_DOC_TYPES, since=SINCE, until=UNTIL)
    assert [(d.doc_id, d.title) for d in docs] == [
        ("1599889", "Guidance 2027 (reapresentação)"),
        ("1599890", "Programa de Recompra e Equity Swap (reapresentação)"),
    ]
    d = docs[0]
    assert d.doc_type == "Fato Relevante" and d.company == B3SA
    assert d.published_at == datetime(2026, 12, 11, 9, 23, tzinfo=TZ)
    assert d.url == "https://www.rad.cvm.gov.br/ENET/frmExibirArquivoIPEExterno.aspx?NumeroProtocoloEntrega=1599889"
    assert d.pdf_url == ("https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx?Tela=ext&numSequencia=1124595"
                         "&numVersao=2&numProtocolo=1599889&descTipo=IPE&CodigoInstituicao=1")


def test_lista_varias_empresas_ordenada(cvm_mock):
    docs = CvmClient().list_documents([SBSP, B3SA], DEFAULT_DOC_TYPES, since=SINCE, until=UNTIL)
    assert [d.doc_id for d in docs] == ["1599889", "1599890", "1600092"]
    assert docs[2].title == "Novo plano de Recompra de Ações"


def test_filtro_de_tipo_ignora_caixa_e_acento(cvm_mock):
    docs = CvmClient().list_documents([B3SA], ["FATO RELEVANTE"], since=SINCE, until=UNTIL)
    assert len(docs) == 2
    assert len(CvmClient().list_documents([B3SA, SBSP], ["Fato Relevante"], since=SINCE, until=UNTIL)) == 3


def test_respeita_since(cvm_mock):
    docs = CvmClient().list_documents([B3SA], DEFAULT_DOC_TYPES,
                                      since=datetime(2026, 12, 11, 9, 24, tzinfo=TZ), until=UNTIL)
    assert [d.doc_id for d in docs] == ["1599890"]


def test_corpo_da_requisicao(cvm_mock):
    CvmClient().list_documents([B3SA], DEFAULT_DOC_TYPES, since=SINCE, until=UNTIL)
    body = json.loads(next(c for c in cvm_mock.calls if c.request.url == RAD_URL).request.body)
    assert body["dataDe"] == "11/12/2026" and body["dataAte"] == "12/12/2026"
    assert body["categoria"] == "IPE_-1_-1_-1" and body["periodo"] == "2"


def test_download_pdf(cvm_mock):
    docs = CvmClient().list_documents([B3SA], DEFAULT_DOC_TYPES, since=SINCE, until=UNTIL)
    assert CvmClient().download_pdf(docs[0]).startswith(b"%PDF")


@responses.activate
def test_falha_http_vira_sourceerror():
    responses.post(RAD_URL, status=500)
    with pytest.raises(SourceError):
        CvmClient().list_documents([B3SA], DEFAULT_DOC_TYPES, since=SINCE, until=UNTIL)


@responses.activate
def test_tem_erro_vira_sourceerror():
    responses.post(RAD_URL, json={"d": {"temErro": True, "msgErro": "x", "dados": ""}})
    with pytest.raises(SourceError):
        CvmClient().list_documents([B3SA], DEFAULT_DOC_TYPES, since=SINCE, until=UNTIL)


@responses.activate
def test_b3_fora_do_ar_vira_sourceerror():
    responses.get(re.compile(re.escape(B3_URL) + ".*"), status=503)
    with pytest.raises(SourceError):
        CvmClient().resolve_tickers(["PETR4"])


@responses.activate
def test_download_que_nao_e_pdf_vira_sourceerror():
    responses.get(re.compile(r"https://www\.rad\.cvm\.gov\.br/ENET/frmDownloadDocumento\.aspx.*"),
                  body="<html>erro</html>")
    d = type("D", (), {"pdf_url": "https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx?x=1"})()
    with pytest.raises(SourceError):
        CvmClient().download_pdf(d)


def test_filtro_ignora_acento(cvm_mock):
    petr = company(("PETR4",), "PETROLEO BRASILEIRO S.A. PETROBRAS", "9512")
    docs = CvmClient().list_documents([petr], ["Comunicacao sobre demandas societarias"], since=SINCE, until=UNTIL)
    assert [d.doc_id for d in docs] == ["1600251"]


@responses.activate
def test_b3_campo_nulo_nao_quebra():
    responses.get(re.compile(re.escape(B3_URL) + ".*"),
                  json={"results": [{"issuingCompany": None, "codeCVM": "1"}, {"issuingCompany": "PETR"}]})
    with pytest.raises(SourceError):
        CvmClient().resolve_tickers(["PETR4"])


@responses.activate
def test_resposta_cvm_d_nulo_vira_sourceerror():
    responses.post(RAD_URL, json={"d": None})
    with pytest.raises(SourceError):
        CvmClient().list_documents([B3SA], DEFAULT_DOC_TYPES, since=SINCE, until=UNTIL)


@responses.activate
def test_registro_com_data_invalida_e_ignorado():
    good = (FIX / "lista_raw.json").read_text(encoding="utf-8")
    data = json.loads(good)
    recs = data["d"]["dados"].split("&*")
    bad = [r.replace("11/12/2026 09:23", "99/99/2026 99:99") for r in recs]
    data["d"]["dados"] = "&*".join(bad)
    responses.post(RAD_URL, json=data)
    docs = CvmClient().list_documents([B3SA], DEFAULT_DOC_TYPES, since=SINCE, until=UNTIL)
    assert [d.doc_id for d in docs] == ["1599890"]


def test_list_all_traz_todas_as_empresas(cvm_mock):
    docs = CvmClient().list_all(["Fato Relevante"], since=SINCE, until=UNTIL)
    assert len({d.cvm_code for d in docs}) > 1 and {d.doc_type for d in docs} == {"Fato Relevante"}
    d = next(d for d in docs if d.doc_id == "1599889")
    assert (d.cvm_code, d.title) == ("21610", "Guidance 2027 (reapresentação)") and "B3" in d.company_name
    assert CvmClient().download_pdf(d).startswith(b"%PDF")


def test_list_all_sem_filtro_de_tipo(cvm_mock):
    todos = CvmClient().list_all(None, since=SINCE, until=UNTIL)
    assert len({d.doc_type for d in todos}) > 3
    assert all(SINCE <= d.published_at for d in todos)


def test_list_all_so_ativos():
    def reg(status, n):
        return "$&".join(["00951-2", "X", "Fato Relevante", "", "", "", "11/12/2026 20:24", status, "1", "AP",
                          f"OpenDownloadDocumentos('1','1','{n}','IPE')", "Assunto"])
    with responses.RequestsMock() as rs:
        rs.post(RAD_URL, json={"d": {"temErro": False, "dados": "&*".join(
            [reg("Ativo", 1), reg("Inativo", 2), reg("Cancelado", 3)])}})
        assert [d.doc_id for d in CvmClient().list_all(None, since=SINCE, until=UNTIL)] == ["1"]
