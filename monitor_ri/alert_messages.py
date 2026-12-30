from .message import MAX_LEN
from .movements import Movements, Totals
from .quotes import TZ, Drop, variation

_MONTHS = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


def _month(month: str) -> str:
    return f"{_MONTHS[int(month[5:7]) - 1]}/{month[2:4]}"


def _decimal(value: float, places: int, sign: bool = False) -> str:
    text = f"{value:{'+' if sign else ''},.{places}f}"
    return text.replace(",", " ").replace(".", ",").replace(" ", ".")


def money(value: float) -> str:
    if round(value) < 1_000:
        return f"R$ {_decimal(value, 0)}"
    if round(value / 1_000) < 1_000:
        return f"R$ {_decimal(value / 1_000, 0)} mil"
    if round(value / 1_000_000, 1) < 1_000:
        return f"R$ {_decimal(value / 1_000_000, 1)} mi"
    return f"R$ {_decimal(value / 1_000_000_000, 1)} bi"


def _traded(t: Totals) -> str:
    parts = []
    if t.sold:
        parts.append(f"venderam {_decimal(t.sold, 0)} ({money(t.sold_value)})")
    if t.bought:
        parts.append(f"compraram {_decimal(t.bought, 0)} ({money(t.bought_value)})")
    return ", ".join(parts)


def _movements_lines(mov: Movements) -> list[str]:
    lines = ["", f"Negociações no mercado, {_month(mov.first_month)} a {_month(mov.last_month)}:"]
    lines += [f"• {group}: {_traded(t) or 'sem negociações'}" for group, t in mov.totals.items()]
    if mov.last_trade_month:
        lines.append(f"Último mês com negociação: {_month(mov.last_trade_month)}")
    if mov.other_in or mov.other_out:
        lines.append(f"Outras entradas: {_decimal(mov.other_in, 0)} · outras saídas: {_decimal(mov.other_out, 0)} "
                     "(transferências, planos etc.)")
    return lines + ["", f"⚠️ Dados até {_month(mov.last_month)}; não incluem os meses seguintes.",
                    f"📄 Formulário: {mov.form_url}"]


def _variations(day: float, two_day: float) -> str:
    return f"{_decimal(day, 1, sign=True)}% hoje · {_decimal(two_day, 1, sign=True)}% em 2 pregões"


def format_drop(drop: Drop, mov: Movements | None) -> str:
    q = drop.quote
    lines = [f"📉 {q.ticker} · {_variations(drop.day_pct, drop.two_day_pct)}"]
    if drop.final:
        lines.append(f"Mínima do dia: R$ {_decimal(drop.price, 2)} · último preço: R$ {_decimal(q.price, 2)}")
    else:
        lines.append(f"R$ {_decimal(drop.price, 2)} às {q.at.astimezone(TZ):%H:%M}")
    for day, amount in q.dividends:
        lines.append(f"ℹ️ Já descontado o provento de {day:%d/%m}: R$ {_decimal(amount, 2)} por ação.")
    if q.dividends:
        lines.append("Sem descontar: "
                     + _variations(variation(drop.price, q.prev_close), variation(drop.price, q.prev2_close)))
    for day in q.splits:
        lines.append(f"⚠️ Houve desdobramento ou grupamento em {day:%d/%m}; a variação pode estar distorcida.")
    lines += _movements_lines(mov) if mov else ["", "Movimentações indisponíveis no momento."]
    return "\n".join(lines)


def format_monthly(month: str, items: list[tuple[str, Movements]], complement: bool) -> list[str]:
    blocks, idle = [], []
    for label, mov in items:
        lines = [f"• {group}: {_traded(t)}" for group, t in mov.totals.items() if _traded(t)]
        if lines:
            blocks.append("\n".join([label, *lines]))
        else:
            idle.append(label)
    if idle:
        blocks.append(f"Sem negociações: {', '.join(idle)}")
    title = f"📊 Negociações de {_month(month)}" + (" · complemento" if complement else "")
    messages = [title]
    for block in blocks:
        if len(messages[-1]) + 2 + len(block) > MAX_LEN:
            messages.append(title)
        messages[-1] += f"\n\n{block}"
    return messages


def format_quote_not_found(tickers: list[str]) -> str:
    return (f"⚠️ Monitor RI: não encontrei cotação para {', '.join(tickers)}. "
            "Esses tickers ficam sem aviso de queda.")


def format_alerts_failure() -> str:
    return ("⚠️ Monitor RI: hoje não consegui concluir a checagem de quedas ou das negociações. "
            "Tento de novo no próximo dia útil.")
