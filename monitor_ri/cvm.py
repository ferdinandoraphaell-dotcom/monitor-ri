import base64
import html
import json
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from .models import Company, Document, RawDocument

RAD_URL = "https://www.rad.cvm.gov.br/ENET/frmConsultaExternaCVM.aspx/ListarDocumentos"
B3_URL = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetInitialCompanies/"
VIEW_URL = "https://www.rad.cvm.gov.br/ENET/frmExibirArquivoIPEExterno.aspx?NumeroProtocoloEntrega={protocolo}"
PDF_URL = ("https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx?Tela=ext&numSequencia={seq}"
           "&numVersao={versao}&numProtocolo={protocolo}&descTipo=IPE&CodigoInstituicao=1")
TZ = ZoneInfo("America/Sao_Paulo")
_DOWNLOAD_RE = re.compile(r"OpenDownloadDocumentos\('(\d+)','(\d+)','(\d+)','IPE'\)")
_DATE_RE = re.compile(r"(\d{2}/\d{2}/\d{4} \d{2}:\d{2})")
_TAG_RE = re.compile(r"<[^>]+>")


class SourceError(Exception):
    pass


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).lower().split())


def _clean(text: str) -> str:
    return " ".join(html.unescape(_TAG_RE.sub(" ", text)).split()).strip(" -")


def _digits(code: str) -> str:
    return str(int(re.sub(r"\D", "", code) or "0"))


class CvmClient:
    def __init__(self, session: requests.Session | None = None, timeout: float = 30):
        self._session = session or requests.Session()
        self._timeout = timeout

    def _b3_lookup(self, root: str) -> dict | None:
        q = base64.b64encode(json.dumps(
            {"language": "pt-br", "pageNumber": 1, "pageSize": 120, "company": root}).encode()).decode()
        try:
            r = self._session.get(B3_URL + q, timeout=self._timeout)
            r.raise_for_status()
            results = r.json().get("results") or []
            match = next((x for x in results
                          if isinstance(x, dict) and str(x.get("issuingCompany") or "").upper() == root), None)
            if match is not None:
                match = {"companyName": str(match.get("companyName") or "").strip(),
                         "codeCVM": _digits(str(match["codeCVM"]))}
        except (requests.RequestException, ValueError, AttributeError, KeyError, TypeError) as e:
            raise SourceError(f"falha ao consultar a B3 ({type(e).__name__})") from None
        return match

    def resolve_tickers(self, tickers: list[str]) -> tuple[list[Company], list[str]]:
        by_root: dict[str, tuple[dict | None, list[str]]] = {}
        for t in tickers:
            root = t[:4].upper()
            if root not in by_root:
                by_root[root] = (self._b3_lookup(root), [])
            by_root[root][1].append(t)
        companies, unknown = [], []
        for info, ts in by_root.values():
            if info is None:
                unknown.extend(ts)
            else:
                companies.append(Company(tickers=tuple(ts), name=info["companyName"], cvm_code=info["codeCVM"]))
        return companies, unknown

    def _records(self, since: datetime, until: datetime | None) -> list[str]:
        until = until or datetime.now(TZ)
        body = {"dataDe": since.astimezone(TZ).strftime("%d/%m/%Y"),
                "dataAte": until.astimezone(TZ).strftime("%d/%m/%Y"),
                "empresa": "", "setorAtividade": "-1", "categoriaEmissor": "-1", "situacaoEmissor": "-1",
                "tipoParticipante": "1,2", "dataReferencia": "", "categoria": "IPE_-1_-1_-1", "periodo": "2",
                "horaIni": "", "horaFim": "", "palavraChave": "", "ultimaDtRef": "false", "tipoEmpresa": "0",
                "token": "", "versaoCaptcha": ""}
        try:
            r = self._session.post(RAD_URL, json=body, timeout=self._timeout)
            r.raise_for_status()
            d = r.json()["d"]
            if not isinstance(d, dict):
                raise TypeError("campo d ausente")
            if d.get("temErro") or d.get("expirouSessao"):
                raise SourceError("a CVM retornou erro na consulta")
            dados = str(d.get("dados") or "")
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            raise SourceError(f"falha ao consultar a CVM ({type(e).__name__})") from None
        return dados.split("&*")

    def list_documents(self, companies: list[Company], doc_types: list[str], since: datetime,
                       until: datetime | None = None) -> list[Document]:
        by_code = {c.cvm_code: c for c in companies}
        return [Document(doc_id=r.doc_id, company=by_code[r.cvm_code], doc_type=r.doc_type, title=r.title,
                         published_at=r.published_at, url=r.url, pdf_url=r.pdf_url)
                for r in self.list_all(doc_types, since, until) if r.cvm_code in by_code]

    def list_all(self, doc_types: list[str] | None, since: datetime, until: datetime | None = None) -> list[RawDocument]:
        wanted = None if doc_types is None else {_norm(t) for t in doc_types}
        docs: dict[str, RawDocument] = {}
        for rec in self._records(since, until):
            try:
                doc = self._parse(rec, wanted)
            except (ValueError, IndexError):  # registro malformado: ignora só ele
                continue
            if doc and doc.published_at >= since:
                docs.setdefault(doc.doc_id, doc)
        return sorted(docs.values(), key=lambda x: (x.published_at, x.doc_id))

    @staticmethod
    def _parse(rec: str, wanted: set[str] | None) -> RawDocument | None:
        f = rec.split("$&")
        if len(f) < 12:
            return None
        if (wanted is not None and _norm(f[2]) not in wanted) or f[7].strip() != "Ativo":
            return None
        m, when = _DOWNLOAD_RE.search(f[10]), _DATE_RE.search(f[6])
        if not m or not when:
            return None
        seq, versao, protocolo = m.groups()
        title = _clean(f[11]) or _clean(f[4]) or _clean(f[3]) or f[2].strip()
        if f[9].strip() == "RE":
            title += " (reapresentação)"
        return RawDocument(doc_id=protocolo, cvm_code=_digits(f[0]), company_name=f[1].strip(), doc_type=f[2].strip(),
                           title=title,
                           published_at=datetime.strptime(when.group(1), "%d/%m/%Y %H:%M").replace(tzinfo=TZ),
                           url=VIEW_URL.format(protocolo=protocolo),
                           pdf_url=PDF_URL.format(seq=seq, versao=versao, protocolo=protocolo))

    def download_pdf(self, doc: Document | RawDocument) -> bytes:
        try:
            r = self._session.get(doc.pdf_url, timeout=self._timeout * 2)
            r.raise_for_status()
        except requests.RequestException as e:
            raise SourceError(f"falha ao baixar o PDF ({type(e).__name__})") from None
        if not r.content.startswith(b"%PDF"):
            raise SourceError("o download não retornou um PDF")
        return r.content
