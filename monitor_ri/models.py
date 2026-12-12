from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Company:
    tickers: tuple[str, ...]
    name: str
    cvm_code: str

    @property
    def label(self) -> str:
        return "/".join(self.tickers)


@dataclass(frozen=True)
class Document:
    doc_id: str
    company: Company
    doc_type: str
    title: str
    published_at: datetime
    url: str
    pdf_url: str
