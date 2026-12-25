from datetime import date, datetime

from .alert_messages import _decimal
from .proventos import TZ, Opportunity


def value_text(value: float) -> str:
    return f"R$ {_decimal(value, 2 if value >= 0.1 else 4)}"


def day_text(day: date | None, today: date) -> str:
    if day is None:
        return "a definir"
    return f"{day:%d/%m/%Y}" if abs((day - today).days) > 365 else f"{day:%d/%m}"


def payment_text(payment: date | None, installments: bool, today: date) -> str:
    if not installments:
        return day_text(payment, today)
    return f"parcelado, 1ª em {day_text(payment, today)}" if payment else "parcelado, datas a definir"


def _pct(value: float) -> str:
    return f"{_decimal(value, 1, sign=True)}%"


def _block(op: Opportunity, today: date) -> list[str]:
    at = op.at.astimezone(TZ)
    when = f"às {at:%H:%M}" if at.date() == today else f"(fechamento de {at:%d/%m})"
    share = f" ({_decimal(op.prior_rise_pct / op.pct * 100, 0)}% do provento)" if op.prior_rise_pct > 0 else ""
    lines = [f"Preço: R$ {_decimal(op.price, 2)} {when}",
             f"Desde 3 pregões antes do relatório: {_pct(op.prior_rise_pct)}{share}",
             f"Alvo ({_pct(op.pct)}): R$ {_decimal(op.target, 2)}"]
    if op.split:
        lines.append("⚠️ Houve desdobramento ou grupamento recente; os percentuais podem estar distorcidos.")
    return lines


def format_opportunity(ops: list[Opportunity], kind: str | None, last_day: date, payment: date | None,
                       installments: bool, url: str, now: datetime) -> str:
    today = now.astimezone(TZ).date()
    lines = [f"💰 {op.ticker} · provento de {value_text(op.value)} ({_decimal(op.pct, 1)}%)" for op in ops]
    lines.append(f"Tipo: {kind} · valor bruto, antes do imposto" if kind
                 else "Tipo não informado no relatório · valor bruto")
    lines.append(f"Comprar até: {day_text(last_day, today)} · Pagamento: {payment_text(payment, installments, today)}")
    for op in ops:
        lines += ["", *([op.ticker] if len(ops) > 1 else []), *_block(op, today)]
    return "\n".join([*lines, "", f"📄 Relatório: {url}"])


def format_target(ticker: str, rise_pct: float) -> str:
    return f"🎯 {ticker} atingiu o alvo: {_pct(rise_pct)} desde o aviso"


def format_last_day(ticker: str, rise_pct: float | None, distorted: bool = False) -> str:
    """rise_pct None: sem cotação de hoje ou, se distorted, preço incomparável com o do aviso."""
    rise = f" · {_pct(rise_pct)} desde o aviso" if rise_pct is not None else ""
    split = ("\n⚠️ Possível desdobramento ou grupamento desde o aviso; confira o alvo." if distorted else "")
    return (f"⏰ {ticker}: hoje é a data com{rise}\n"
            f"Quem vender hoje não recebe o provento. Amanhã a ação costuma abrir descontada.{split}")


def format_update(ticker: str, changes: list[tuple[str, str, str]], url: str) -> str:
    lines = [f"{field}: {before} → {after}" for field, before, after in changes]
    return "\n".join([f"✏️ {ticker}: provento corrigido", *lines, "", f"📄 Relatório: {url}"])


def target_text(pct: float, target: float) -> str:
    return f"novo alvo ({_pct(pct)}): R$ {_decimal(target, 2)}"


def format_unpriced(values: dict[str, float], last_day: date, url: str, today: date) -> str:
    items = ", ".join(f"{t} ({value_text(v)})" for t, v in values.items())
    return (f"⚠️ Radar: não consegui a cotação de {items}, com provento novo. "
            f"Comprar até: {day_text(last_day, today)}. Confira:\n{url}")


def format_unreadable(company: str, url: str) -> str:
    return f"⚠️ Radar: {company} publicou um provento que não consegui ler. Confira:\n{url}"
