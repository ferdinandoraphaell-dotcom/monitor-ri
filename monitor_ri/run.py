import time
from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .config import Config
from .cvm import SourceError
from .message import format_document, format_failure, format_heartbeat, format_recovery, format_started, format_unknown
from .state import State, add_seen, doc_key, is_seen, load_state, prune, save_state
from .whatsapp import SendError, Sender

TZ = ZoneInfo("America/Sao_Paulo")
FAILURE_ALERT_AT = 6
HEARTBEAT_HOUR = 8
WINDOW = timedelta(hours=24)
SEND_PAUSE_S = 5.0
TIME_BUDGET_S = 360  # job tem 12 min; documentos que não couberem ficam para a próxima execução
MAX_SEND_ATTEMPTS = 3


def _try_send(sender: Sender, text: str) -> bool:
    try:
        sender.send(text)
        return True
    except SendError:
        return False


def run_once(cfg: Config, cvm, summarizer, sender: Sender, now: datetime,
             ping: Callable[[], None] = lambda: None, sleep: Callable[[float], None] = time.sleep,
             clock: Callable[[], float] = time.monotonic) -> dict[str, int]:
    started = clock()
    stats = {"novos": 0, "enviados": 0, "falhas_envio": 0, "desconhecidos": 0, "fonte_ok": 0}
    state = load_state(cfg.state_path) or State()
    salt = cfg.state_salt
    try:
        companies, unknown = cvm.resolve_tickers(cfg.tickers)
        docs = cvm.list_documents(companies, cfg.doc_types, since=now - WINDOW, until=now)
    except SourceError:
        state.consecutive_failures += 1
        if state.consecutive_failures == FAILURE_ALERT_AT:
            _try_send(sender, format_failure(FAILURE_ALERT_AT))
        save_state(cfg.state_path, state)
        return stats

    stats["fonte_ok"] = 1
    if state.consecutive_failures >= FAILURE_ALERT_AT:
        _try_send(sender, format_recovery())
    state.consecutive_failures = 0
    ping()

    stats["desconhecidos"] = len(unknown)
    if unknown:
        key = doc_key(",".join(sorted(unknown)), salt)
        if key not in state.warned_unknown and _try_send(sender, format_unknown(unknown)):
            state.warned_unknown.append(key)

    today = now.astimezone(TZ).date().isoformat()
    if not state.initialized:
        for d in docs:
            add_seen(state, doc_key(d.doc_id, salt))
        _try_send(sender, format_started(len(companies)))
        state.initialized = True
        if now.astimezone(TZ).hour >= HEARTBEAT_HOUR:  # a mensagem de início substitui o aviso de hoje
            state.last_heartbeat_date = today
        save_state(cfg.state_path, state)
        return stats

    first_send = True
    for d in docs:
        key = doc_key(d.doc_id, salt)
        if is_seen(state, key):
            continue
        if clock() - started > TIME_BUDGET_S:
            break
        stats["novos"] += 1
        try:
            summary = summarizer.summarize(cvm.download_pdf(d), d)
        except SourceError:
            summary = None
        if not first_send:
            sleep(SEND_PAUSE_S)
        first_send = False
        if _try_send(sender, format_document(d, summary)):
            add_seen(state, key)
            state.attempts.pop(key, None)
            state.sent_since_heartbeat += 1
            stats["enviados"] += 1
        else:
            stats["falhas_envio"] += 1
            state.attempts[key] = state.attempts.get(key, 0) + 1
            if state.attempts[key] >= MAX_SEND_ATTEMPTS:  # evita repetir a mesma mensagem por 24h
                add_seen(state, key)
                state.attempts.pop(key, None)
        save_state(cfg.state_path, state)  # se o job for morto, o que já saiu não sai de novo

    local = now.astimezone(TZ)
    if local.hour >= HEARTBEAT_HOUR and state.last_heartbeat_date != today:
        if _try_send(sender, format_heartbeat(state.sent_since_heartbeat)):
            state.sent_since_heartbeat = 0
            state.last_heartbeat_date = today

    prune(state)
    save_state(cfg.state_path, state)
    return stats
