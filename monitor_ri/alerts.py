"""Aviso de queda com as negociações da diretoria e resumo mensal dessas negociações."""
import time as _time
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, time, timedelta

from .alert_messages import format_alerts_failure, format_drop, format_monthly, format_quote_not_found
from .config import Config
from .cvm import SourceError
from .movements import Movements, VlmoData
from .quotes import TZ, QuoteError, QuoteNotFound, find_drop
from .run import MAX_SEND_ATTEMPTS, SEND_PAUSE_S
from .state import AlertState, doc_key, load_state, save_state
from .whatsapp import SendError, Sender

MARKET_OPEN, FINAL_CHECK, GIVE_UP, MONTHLY_CHECK = time(10, 0), time(18, 30), time(22, 0), time(9, 0)
TIME_BUDGET_S = 120
STALE_AFTER = timedelta(days=6)  # maior que qualquer feriado prolongado da B3


class _Run:
    def __init__(self, cfg: Config, quotes, cvm, vlmo, sender: Sender, now: datetime,
                 sleep: Callable[[float], None], clock: Callable[[], float]):
        self.cfg, self.quotes, self.cvm, self.vlmo, self.sender = cfg, quotes, cvm, vlmo, sender
        self.now = now.astimezone(TZ)
        self.today = self.now.date().isoformat()
        self._sleep, self._clock, self._started = sleep, clock, clock()
        self._path = cfg.state_path.with_name("alerts.json")
        self.state = load_state(self._path, AlertState) or AlertState()
        self._sent_any = False
        self._data: VlmoData | None = None
        self._data_failed = False

    def save(self) -> None:
        s = self.state
        s.alerted, s.monthly_seen = s.alerted[-500:], s.monthly_seen[-5000:]
        s.attempts = dict(list(s.attempts.items())[-100:])
        save_state(self._path, s)

    def key(self, value: str) -> str:
        return doc_key(value, self.cfg.state_salt)

    def out_of_time(self) -> bool:
        return self._clock() - self._started > TIME_BUDGET_S

    def send(self, text: str) -> bool:
        if self._sent_any:
            self._sleep(SEND_PAUSE_S)
        self._sent_any = True
        try:
            self.sender.send(text)
            return True
        except SendError:
            return False

    def exhausted(self, key: str) -> bool:
        return self.state.attempts.get(key, 0) >= MAX_SEND_ATTEMPTS

    def count_failure(self, key: str) -> None:
        self.state.attempts[key] = self.state.attempts.get(key, 0) + 1

    def cvm_data(self) -> VlmoData:
        if self._data_failed:
            raise SourceError("negociações indisponíveis nesta execução")
        if self._data is None:
            try:
                self._data = self.vlmo.load(self.now.date())
            except SourceError:
                self._data_failed = True
                raise
        return self._data

    def movements_of(self, ticker: str) -> Movements | None:
        try:
            companies, _ = self.cvm.resolve_tickers([ticker])
            return self.cvm_data().movements(companies[0].cvm_code) if companies else None
        except SourceError:
            return None

    # --- quedas ---

    def check_drops(self, final: bool) -> bool:
        """True se todas as ações foram checadas e nenhum envio ficou pendente."""
        complete, missing, latest, failed_now = True, [], None, set()
        for ticker in self.cfg.tickers:
            key = self.key(f"{self.today}:{ticker[:4]}")
            if key in self.state.alerted:
                latest = self.now
                continue
            # Tentativas ao vivo e da checagem final são contadas à parte: a final ainda pode salvar o aviso.
            attempt = self.key(f"{self.today}:{ticker[:4]}:{'final' if final else 'vivo'}")
            if key in failed_now or self.exhausted(attempt):
                latest, complete = self.now, False
                continue
            if self.out_of_time():
                return False
            try:
                quote = self.quotes.get_quote(ticker)
            except QuoteNotFound:
                missing.append(ticker)
                continue
            except QuoteError:
                complete = False
                continue
            latest = max(latest or quote.at, quote.at)
            if quote.at.astimezone(TZ).date() != self.now.date():
                continue
            drop = find_drop(quote, self.cfg.drop_day_pct, self.cfg.drop_2d_pct, final)
            if drop is None:
                continue
            if self.send(format_drop(drop, self.movements_of(ticker))):
                self.state.alerted.append(key)
            else:
                self.count_failure(attempt)
                failed_now.add(key)
                complete = False
            self.save()
        if latest is None or self.now - latest > STALE_AFTER:  # nenhuma cotação válida: a fonte é que falhou
            return False
        self._warn_missing(missing)
        return complete

    def _warn_missing(self, tickers: list[str]) -> None:
        new = [t for t in tickers if self.key(t) not in self.state.warned_tickers]
        if new and self.send(format_quote_not_found(new)):
            self.state.warned_tickers += [self.key(t) for t in new]
            self.save()

    # --- resumo mensal ---

    def check_monthly(self) -> bool:
        if self.out_of_time():
            return False
        try:
            companies, _ = self.cvm.resolve_tickers(self.cfg.tickers)
            data = self.cvm_data()
        except SourceError:
            return False
        s = self.state
        new: dict[str, list[tuple[str, str, Movements]]] = defaultdict(list)
        complete = True
        for c in companies:
            try:
                mov = data.movements(c.cvm_code, 1)
            except SourceError:
                complete = False
                continue
            if mov is None:
                continue
            key = self.key(f"{mov.last_month}:{c.cvm_code}")
            if key not in s.monthly_seen:
                new[mov.last_month].append((key, c.label, mov))
        for month in sorted(new):
            items = new[month]
            if s.monthly_initialized:
                complement = s.monthly_reported is not None and month <= s.monthly_reported
                attempt = self.key(f"{self.today}:mensal:{month}")
                if self.exhausted(attempt):  # volta a tentar amanhã
                    complete = False
                    continue
                texts = format_monthly(month, [(label, mov) for _, label, mov in items], complement)
                if not all(self.send(t) for t in texts):
                    self.count_failure(attempt)
                    complete = False
                    continue
            s.monthly_seen += [key for key, _, _ in items]
            s.monthly_reported = max(s.monthly_reported or month, month)
            self.save()
        s.monthly_initialized = True
        return complete

    def run(self) -> None:
        s, at = self.state, self.now.time()
        weekday = self.now.weekday() < 5
        if weekday and MARKET_OPEN <= at < FINAL_CHECK:
            self.check_drops(final=False)
        elif weekday and at >= FINAL_CHECK and s.final_date != self.today and self.check_drops(final=True):
            s.final_date = self.today
        if at >= MONTHLY_CHECK and s.monthly_check_date != self.today and self.check_monthly():
            s.monthly_check_date = self.today
        pending = (weekday and s.final_date != self.today) or s.monthly_check_date != self.today
        if at >= GIVE_UP and pending and s.failure_date != self.today and self.send(format_alerts_failure()):
            s.failure_date = self.today
        self.save()


def run_alerts(cfg: Config, quotes, cvm, vlmo, sender: Sender, now: datetime,
               sleep: Callable[[float], None] = _time.sleep, clock: Callable[[], float] = _time.monotonic) -> None:
    _Run(cfg, quotes, cvm, vlmo, sender, now, sleep, clock).run()
