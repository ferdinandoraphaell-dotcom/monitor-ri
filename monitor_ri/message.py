from zoneinfo import ZoneInfo

from .models import Document

MAX_LEN = 1500
TZ = ZoneInfo("America/Sao_Paulo")
NO_SUMMARY = "(resumo indisponível)"
ELLIPSIS = "…"


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + ELLIPSIS


def format_document(doc: Document, summary: str | None) -> str:
    when = doc.published_at.astimezone(TZ).strftime("%d/%m/%Y %H:%M")
    footer = f"\n\n📄 Documento original: {doc.url}"
    first = f"📢 {doc.company.label} · {doc.doc_type}\n"
    body = (summary or "").strip() or NO_SUMMARY
    budget = MAX_LEN - len(footer) - len(first) - len(when) - 3  # 3 = "\n" após título + "\n\n" antes do corpo
    title = _cut(doc.title, max(20, budget // 3))
    budget -= len(title)
    body = _cut(body, max(1, budget))
    return f"{first}{title}\n{when}\n\n{body}{footer}"


def format_heartbeat(sent: int) -> str:
    return f"✅ Monitor RI ativo · {sent} documento(s) enviado(s) desde o último aviso."


def format_failure(attempts: int) -> str:
    return (f"⚠️ Monitor RI: não consigo consultar a CVM há cerca de 1h ({attempts} tentativas seguidas). "
            "Continuo tentando.")


def format_recovery() -> str:
    return "✅ Monitor RI voltou a consultar a CVM normalmente."


def format_started(n_companies: int) -> str:
    return (f"🔔 Monitor RI iniciado. Acompanhando {n_companies} empresa(s). Comunicados anteriores foram "
            "ignorados; você receberá apenas os novos.")


def format_unknown(tickers: list[str]) -> str:
    return ("⚠️ Monitor RI: não encontrei estes tickers entre as companhias abertas e não vou acompanhá-los: "
            f"{', '.join(tickers)}. FIIs, ETFs e BDRs não são monitorados.")
