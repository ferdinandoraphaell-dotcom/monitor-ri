from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

import requests

YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}.SA?range=1mo&interval=1d&events=div,splits"
YAHOO_HISTORY_URL = YAHOO_URL.replace("range=1mo", "range=6mo")
TZ = ZoneInfo("America/Sao_Paulo")
_EPS = 1e-9


class QuoteError(Exception):
    pass


class QuoteNotFound(QuoteError):
    pass


@dataclass(frozen=True)
class Quote:
    ticker: str
    price: float
    low: float
    at: datetime
    prev_close: float
    prev2_close: float
    dividends: tuple[tuple[date, float], ...] = ()
    splits: tuple[date, ...] = ()


@dataclass(frozen=True)
class Drop:
    quote: Quote
    price: float
    day_pct: float
    two_day_pct: float
    final: bool


@dataclass(frozen=True)
class History:
    """Pregões em ordem: data, fechamento (0.0 se a fonte não informou) e volume."""
    ticker: str
    price: float
    at: datetime
    bars: tuple[tuple[date, float, int], ...]
    splits: tuple[date, ...]


def variation(price: float, base: float) -> float:
    return (price / base - 1) * 100


def find_drop(q: Quote, day_pct: float, two_day_pct: float, final: bool = False) -> Drop | None:
    price = min(q.low, q.price) if final else q.price
    # Como na B3: o provento sai do fechamento anterior, para a queda não incluir o que será pago ao acionista.
    today = sum(amount for d, amount in q.dividends if d == q.at.astimezone(TZ).date())
    window = sum(amount for _, amount in q.dividends)
    day = variation(price, q.prev_close - today)
    two = variation(price, q.prev2_close - window)
    if day <= -day_pct + _EPS or two <= -two_day_pct + _EPS:
        return Drop(quote=q, price=price, day_pct=day, two_day_pct=two, final=final)
    return None


def _day(timestamp: float) -> date:
    return datetime.fromtimestamp(timestamp, TZ).date()


class YahooClient:
    def __init__(self, session: requests.Session | None = None, timeout: float = 15):
        self._session = session or requests.Session()
        self._timeout = timeout

    def get_quote(self, ticker: str) -> Quote:
        return self._fetch(YAHOO_URL, ticker, self._parse)

    def get_history(self, ticker: str) -> History:
        return self._fetch(YAHOO_HISTORY_URL, ticker, self._parse_history)

    def _fetch(self, url: str, ticker: str, parse: Callable):
        try:
            r = self._session.get(url.format(ticker=ticker), headers={"User-Agent": "Mozilla/5.0"},
                                  timeout=self._timeout)
            if r.status_code == 404:
                raise QuoteNotFound("ticker sem cotação")
            r.raise_for_status()
            return parse(ticker, r.json()["chart"]["result"][0])
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            raise QuoteError(f"falha ao consultar a cotação ({type(e).__name__})") from None

    @staticmethod
    def _parse_history(ticker: str, result: dict) -> History:
        meta, quote = result["meta"], result["indicators"]["quote"][0]
        splits = ((result.get("events") or {}).get("splits") or {}).values()
        return History(ticker=ticker, price=float(meta["regularMarketPrice"]),
                       at=datetime.fromtimestamp(meta["regularMarketTime"], TZ),
                       bars=tuple((_day(t), float(c or 0), int(v or 0))
                                  for t, c, v in zip(result["timestamp"], quote["close"], quote["volume"])),
                       splits=tuple(sorted(_day(e["date"]) for e in splits)))

    @staticmethod
    def _parse(ticker: str, result: dict) -> Quote:
        meta = result["meta"]
        at = datetime.fromtimestamp(meta["regularMarketTime"], TZ)
        closes = result["indicators"]["quote"][0]["close"]
        previous = [(_day(t), c) for t, c in zip(result["timestamp"], closes) if _day(t) < at.date()]
        (prev2_day, prev2), (_, prev) = previous[-2:]
        if not prev or not prev2:  # pular o vazio compararia com o pregão errado
            raise ValueError("fechamento recente ausente")
        events = result.get("events") or {}

        def in_window(kind: str) -> list[tuple[date, dict]]:
            found = [(_day(e["date"]), e) for e in (events.get(kind) or {}).values()]
            return sorted(((d, e) for d, e in found if prev2_day < d <= at.date()), key=lambda x: x[0])

        dividends = tuple((d, float(e["amount"])) for d, e in in_window("dividends"))
        if sum(amount for _, amount in dividends) >= min(prev, prev2):
            raise ValueError("provento maior que o fechamento")
        return Quote(ticker=ticker, price=float(meta["regularMarketPrice"]), low=float(meta["regularMarketDayLow"]),
                     at=at, prev_close=float(prev), prev2_close=float(prev2),
                     dividends=dividends,
                     splits=tuple(d for d, _ in in_window("splits")))
