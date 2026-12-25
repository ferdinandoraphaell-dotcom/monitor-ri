"""Radar de proventos: avisa proventos novos de toda a bolsa e acompanha o alvo até a data com."""
import time as _time
from collections.abc import Callable
from datetime import date, datetime, time, timedelta

from .config import Config
from .cvm import SourceError
from .models import RawDocument
from .proventos import (TZ, Opportunity, Report, ReportError, can_still_buy, evaluate, kind_from_titles,
                        parse_report)
from .quotes import QuoteError, QuoteNotFound
from .radar_messages import (day_text, format_last_day, format_opportunity, format_target, format_unreadable,
                             format_update, payment_text, value_text)
from .run import MAX_SEND_ATTEMPTS, SEND_PAUSE_S
from .state import RadarState, load_state, save_state
from .whatsapp import SendError, Sender

REPORT_TYPE = "Relatório Proventos"
WINDOW, ANNOUNCE_WINDOW, UNREADABLE_AFTER, KEEP = timedelta(hours=72), timedelta(days=7), timedelta(hours=48), timedelta(days=60)
TRACK_FROM, TRACK_UNTIL = time(10, 0), time(18, 30)
TIME_BUDGET_S = 90
MAX_UNREADABLE_PER_DAY = 3
MAX_AI_READS = 2
_EPS = 1e-9


def _iso(day: date | None) -> str | None:
    return day.isoformat() if day else None


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


class _Radar:
    def __init__(self, cfg: Config, cvm, quotes, summarizer, sender: Sender, now: datetime,
                 sleep: Callable[[float], None], clock: Callable[[], float]):
        self.cfg, self.cvm, self.quotes, self.summarizer, self.sender = cfg, cvm, quotes, summarizer, sender
        self.now = now.astimezone(TZ)
        self.today = self.now.date()
        self._sleep, self._clock, self._started = sleep, clock, clock()
        self._path = cfg.state_path.with_name("radar.json")
        self.state = load_state(self._path, RadarState) or RadarState()
        self._sent_any = False

    # --- apoio ---

    def out_of_time(self) -> bool:
        return self._clock() - self._started > TIME_BUDGET_S

    def save(self) -> None:
        self.state.seen = self.state.seen[-5000:]
        save_state(self._path, self.state)

    def send(self, text: str, key: str) -> bool:
        """Envia; após MAX_SEND_ATTEMPTS falhas da mesma mensagem, só volta a tentar no dia seguinte."""
        attempt = f"{self.today}:{key}"
        if self.state.attempts.get(attempt, 0) >= MAX_SEND_ATTEMPTS:
            return False
        if self._sent_any:
            self._sleep(SEND_PAUSE_S)
        self._sent_any = True
        try:
            self.sender.send(text)
            return True
        except SendError:
            self.state.attempts[attempt] = self.state.attempts.get(attempt, 0) + 1
            self.save()
            return False

    # --- leitura dos relatórios ---

    def read_reports(self, reports: list[RawDocument]) -> None:
        for doc in reports:
            if doc.doc_id in self.state.seen:
                continue
            if self.out_of_time():
                return
            try:
                self.merge(parse_report(self.cvm.download_pdf(doc), doc.published_at), doc)
            except SourceError:
                if self.now - doc.published_at < UNREADABLE_AFTER:
                    continue
                self.warn_unreadable(doc)
            except ReportError:
                self.warn_unreadable(doc)
            self.state.seen.append(doc.doc_id)
            self.save()

    def warn_unreadable(self, doc: RawDocument) -> None:
        count = self.state.unreadable.get(str(self.today), 0)
        if count < MAX_UNREADABLE_PER_DAY and self.send(format_unreadable(doc.company_name, doc.url), doc.doc_id):
            self.state.unreadable = {str(self.today): count + 1}

    def merge(self, report: Report, doc: RawDocument) -> None:
        if not report.items:
            return
        values: dict[str, float] = {}
        for item in report.items:
            values[item.ticker] = values.get(item.ticker, 0.0) + item.value
        payments = [i.payment for i in report.items if i.payment]
        pid = f"{doc.cvm_code}:{report.provento_id}"
        known = self.state.proventos.get(pid)
        gid = known["group"] if known else self.find_group(doc.cvm_code, report) or pid
        self.state.proventos[pid] = {
            "group": gid, "values": values, "payment": _iso(min(payments, default=None)),
            "installments": any(i.installments for i in report.items)}
        group = self.state.groups.setdefault(gid, {"cvm": doc.cvm_code, "announced": _iso(report.announced),
                                                   "approved": _iso(report.approved), "sent": None, "done": False})
        group |= {"last_day": _iso(report.last_day), "url": doc.url, "dirty": True}
        self.state.groups[gid] = group

    def find_group(self, cvm_code: str, report: Report) -> str | None:
        return next((gid for gid, g in self.state.groups.items()
                     if (g["cvm"], g["announced"], g["last_day"])
                     == (cvm_code, _iso(report.announced), _iso(report.last_day))), None)

    def summary(self, gid: str) -> dict:
        """Soma dos proventos do grupo, no formato comparado para detectar correções."""
        members = [p for p in self.state.proventos.values() if p["group"] == gid]
        values: dict[str, float] = {}
        for p in members:
            for ticker, value in p["values"].items():
                values[ticker] = values.get(ticker, 0.0) + value
        return {"values": values, "last_day": self.state.groups[gid]["last_day"],
                "payment": min((p["payment"] for p in members if p["payment"]), default=None),
                "installments": any(p["installments"] for p in members)}

    # --- avisos ---

    def notify(self, docs: list[RawDocument]) -> None:
        for gid, group in list(self.state.groups.items()):
            if not group["dirty"]:
                continue
            if self.out_of_time():
                return
            done = self.correct(gid, group) if group["sent"] else self.offer(gid, group, docs)
            if done:
                group["dirty"] = False
                self.save()

    def offer(self, gid: str, group: dict, docs: list[RawDocument]) -> bool:
        """True quando não há mais nada a fazer com o grupo até ele mudar."""
        data = self.summary(gid)
        last_day, announced = _day(data["last_day"]), _day(group["announced"])
        if not can_still_buy(last_day, self.now):
            return True
        found: list[Opportunity] = []
        for ticker, value in data["values"].items():
            try:
                found.append(evaluate(ticker, value, announced, self.quotes.get_history(ticker)))
            except QuoteNotFound:
                continue
            except QuoteError:
                return False
        ops = [o for o in found if o.pct >= self.cfg.radar_min_pct - _EPS and o.turnover >= self.cfg.radar_min_volume]
        if not ops:
            return True
        main = max(ops, key=lambda o: o.turnover)
        if "kind" not in group:
            group["kind"] = self.find_kind(group, main.value, docs)
        text = format_opportunity(ops, group["kind"], last_day, _day(data["payment"]), data["installments"],
                                  group["url"], self.now)
        if not self.send(text, gid):
            return False
        group["sent"] = data | {"ticker": main.ticker, "price": main.price, "pct": main.pct,
                                "day": _iso(self.today)}
        return True

    def find_kind(self, group: dict, value: float, docs: list[RawDocument]) -> str | None:
        # O relatório costuma sair de 1 a 4 dias depois da aprovação e do anúncio.
        since = min(group["approved"], group["announced"])
        related = [d for d in docs if d.cvm_code == group["cvm"]
                   and d.doc_type not in (REPORT_TYPE, "Aviso aos Debenturistas")
                   and _iso(d.published_at.astimezone(TZ).date()) >= since]
        kind = kind_from_titles([d.title for d in related])
        if kind:
            return kind
        # Primeiro os que citam proventos no título; depois os tipos em que eles costumam sair.
        candidates = [d for d in related if any(w in d.title.lower() for w in ("dividendo", "juros", "jcp", "provento"))]
        candidates += [d for d in related if d not in candidates
                       and d.doc_type in ("Aviso aos Acionistas", "Fato Relevante")]
        for doc in candidates[:MAX_AI_READS]:
            try:
                kind = self.summarizer.classify_provento(self.cvm.download_pdf(doc), value)
            except SourceError:
                continue
            if kind:
                return kind
        return None

    def correct(self, gid: str, group: dict) -> bool:
        sent, new, today = group["sent"], self.summary(gid), self.today
        ticker = sent["ticker"]
        before, after = sent["values"].get(ticker, 0.0), new["values"].get(ticker, 0.0)
        pairs = [("Valor", value_text(before), value_text(after) if after else "sem provento"),
                 ("Data com", day_text(_day(sent["last_day"]), today), day_text(_day(new["last_day"]), today)),
                 ("Pagamento", payment_text(_day(sent["payment"]), sent["installments"], today),
                  payment_text(_day(new["payment"]), new["installments"], today))]
        changes = [p for p in pairs if p[1] != p[2]]
        if changes and not self.send(format_update(ticker, changes, group["url"]), f"{gid}:correcao"):
            return False
        group["sent"] = sent | new | {"pct": sent["pct"] * after / before if before else sent["pct"]}
        group["done"] = group["done"] or not after
        return True

    # --- acompanhamento ---

    def track(self) -> None:
        if self.now.weekday() >= 5 or not TRACK_FROM <= self.now.time() < TRACK_UNTIL:
            return
        for gid, group in self.state.groups.items():
            sent = group["sent"]
            if not sent or group["done"]:
                continue
            last_day = _day(sent["last_day"])
            if last_day < self.today:
                group["done"] = True
                continue
            if self.out_of_time():
                return
            try:
                quote = self.quotes.get_quote(sent["ticker"])
            except QuoteError:
                continue
            if quote.at.astimezone(TZ).date() != self.today:
                continue
            rise = (quote.price / sent["price"] - 1) * 100
            if rise >= sent["pct"] - _EPS:
                text = format_target(sent["ticker"], rise)
            elif last_day == self.today and sent["day"] != _iso(self.today):
                text = format_last_day(sent["ticker"], rise)
            else:
                continue
            if self.send(text, f"{gid}:venda"):
                group["done"] = True
                self.save()

    def prune(self) -> None:
        limit = _iso(self.today - KEEP)
        s = self.state
        s.groups = {k: g for k, g in s.groups.items() if g["last_day"] >= limit}
        s.proventos = {k: p for k, p in s.proventos.items() if p["group"] in s.groups}
        s.attempts = {k: n for k, n in s.attempts.items() if k.startswith(str(self.today))}

    def run(self) -> None:
        try:
            docs = self.cvm.list_all(None, self.now - ANNOUNCE_WINDOW, self.now)
        except SourceError:
            docs = None
        if docs is not None:
            reports = [d for d in docs if d.doc_type == REPORT_TYPE and d.published_at >= self.now - WINDOW]
            if not self.state.initialized:
                self.state.seen = [d.doc_id for d in reports]
                self.state.initialized = True
            self.read_reports(reports)
        self.notify(docs or [])
        self.track()
        self.prune()
        self.save()


def run_radar(cfg: Config, cvm, quotes, summarizer, sender: Sender, now: datetime,
              sleep: Callable[[float], None] = _time.sleep, clock: Callable[[], float] = _time.monotonic) -> None:
    _Radar(cfg, cvm, quotes, summarizer, sender, now, sleep, clock).run()
