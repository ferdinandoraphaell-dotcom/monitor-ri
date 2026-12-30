"""Leitura do "Relatório Proventos" da CVM e avaliação de cada provento."""
import io
import logging
import re
import statistics
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from pypdf import PdfReader

from .quotes import History, QuoteError

logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # o log é público; o pypdf avisa sobre PDFs defeituosos

TZ = ZoneInfo("America/Sao_Paulo")
LAST_BUY_TIME = time(16, 30)
_DATE = r"\d{2}/\d{2}/\d{4}"
_ISIN = re.compile(r"BR(?:\s?[A-Z0-9]){9}\s?\d(?=\s)")
_VALUE = re.compile(r"\s+(\d[\d.]*,\d{7,11}(?:\s*\n\d{1,4})?)(?=\s|$)")  # 11 casas, partidas em qualquer ponto
_SUFFIX = {"ACNOR": "3", "ACNPR": "4", "ACNPA": "5", "ACNPB": "6", "ACNPC": "7"}


class ReportError(Exception):
    pass


@dataclass(frozen=True)
class Item:
    ticker: str
    value: float
    payment: date | None
    installments: bool


@dataclass(frozen=True)
class Report:
    provento_id: str
    version: int
    announced: date
    last_day: date
    items: tuple[Item, ...]
    approved: date  # aprovação do provento, em geral 1 a 4 dias antes do relatório


@dataclass(frozen=True)
class Opportunity:
    ticker: str
    value: float
    pct: float
    price: float
    at: datetime
    target: float
    prior_rise_pct: float
    turnover: float
    split: bool


def _date(text: str) -> date:
    return datetime.strptime(text, "%d/%m/%Y").date()


def ticker_from_isin(isin: str) -> str | None:
    root, kind = isin[2:6], isin[6:11]
    suffix = "11" if kind.startswith(("CDAM", "UNT")) else _SUFFIX.get(kind)
    return root + suffix if suffix else None


def _items(body: str, parcels: str) -> tuple[Item, ...]:
    found = list(_ISIN.finditer(body))
    items = []
    for i, m in enumerate(found):
        ticker = ticker_from_isin(re.sub(r"\s", "", m[0]))
        if ticker is None:
            continue
        rest = body[m.end():found[i + 1].start() if i + 1 < len(found) else None]
        value = _VALUE.match(rest)
        digits = re.sub(r"\s", "", value[1]) if value else ""
        if len(digits.partition(",")[2]) != 11:
            raise ReportError("valor ilegível")
        dates = re.findall(_DATE, rest)
        items.append(Item(ticker, float(digits.replace(".", "").replace(",", ".")),
                          _date(dates[-1]) if dates else None, "Parcelado" in rest))
    split = [x for x in items if x.installments]
    if split:
        total = sum(float(v) for v in re.findall(r"(?m)^\s*(?:" + _DATE + r"\s+)?(\d+\.\d+)\s*$", parcels))
        # A tabela traz as parcelas uma vez só ou repetidas para cada classe.
        if not any(abs(total - s) <= 0.01 * s for s in (sum(x.value for x in split), *{x.value for x in split})):
            raise ReportError("parcelas não batem com o total")
        dates = [_date(d) for d in re.findall(_DATE, parcels)]
        first = min(dates) if dates else None
        items = [Item(x.ticker, x.value, first, True) if x.installments else x for x in items]
    return tuple(items)


def parse_text(text: str, delivered: datetime) -> Report:
    days = re.search(rf"com Direitos\s+({_DATE})\s+({_DATE})", text)
    ident = re.search(rf"Data Envio\s+(\d+)\s+(\d+)\s+{_DATE}", text)
    table = re.search(r"Código ISIN.*?Data\s+Pagamento\s(.*?)(?:Parcelamento(.*)|$)", text, re.S)
    if not (days and ident and table):
        raise ReportError("relatório fora do modelo")
    version = int(ident[2])
    original = re.search(rf"({_DATE})\s+\d{{6}}IPE", text)
    announced = delivered.astimezone(TZ).date() if version == 1 or not original else _date(original[1])
    return Report(ident[1], version, announced, _date(days[2]), _items(table[1] + "\n", table[2] or ""),
                  _date(days[1]))


def parse_report(pdf: bytes, delivered: datetime) -> Report:
    try:
        text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    except Exception as e:  # noqa: BLE001 — o pypdf levanta tipos variados em arquivos defeituosos
        raise ReportError(f"PDF ilegível ({type(e).__name__})") from None
    try:
        return parse_text(text, delivered)
    except ValueError:
        raise ReportError("data ou valor inválido") from None


def can_still_buy(last_day: date, now: datetime) -> bool:
    local = now.astimezone(TZ)
    return last_day > local.date() or (last_day == local.date() and local.time() < LAST_BUY_TIME)


def evaluate(ticker: str, value: float, announced: date, h: History) -> Opportunity:
    before = [b for b in h.bars if b[0] < announced]
    if any(close <= 0 for _, close, _ in before[-3:]):
        raise QuoteError("fechamento recente ausente")
    before = [b for b in before if b[1] > 0]
    if len(before) < 20 or h.price <= 0:
        raise QuoteError("histórico insuficiente")
    base_day, base, _ = before[-3]
    pct = value / before[-1][1] * 100
    return Opportunity(
        ticker=ticker, value=value, pct=pct, price=h.price, at=h.at, target=h.price * (1 + pct / 100),
        prior_rise_pct=(h.price / base - 1) * 100, turnover=statistics.median(c * v for _, c, v in before[-60:]),
        split=any(base_day < d <= h.at.date() for d in h.splits))


def kind_from_titles(titles: list[str]) -> str | None:
    text = unicodedata.normalize("NFKD", " ".join(titles)).encode("ascii", "ignore").decode().lower()
    dividend = "dividend" in text
    jcp = re.search(r"juros sobre|\bjcp\b|\bjscp\b", text) is not None
    if dividend == jcp:
        return None
    return "dividendo" if dividend else "JCP"
