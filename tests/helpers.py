from datetime import UTC, datetime

from monitor_ri.models import Company, Document


def company(tickers=("PETR4",), name="PETROLEO BRASILEIRO S.A. PETROBRAS", cvm_code="9512"):
    return Company(tickers=tuple(tickers), name=name, cvm_code=cvm_code)


def doc(doc_id="1600251", tickers=("PETR4",), doc_type="Fato Relevante", title="Aprovação de dividendos",
        published_at=datetime(2026, 12, 11, 22, 42, tzinfo=UTC), url="https://exemplo/doc.pdf",
        pdf_url="https://exemplo/download.pdf"):
    return Document(doc_id=doc_id, company=company(tickers), doc_type=doc_type, title=title,
                    published_at=published_at, url=url, pdf_url=pdf_url)
