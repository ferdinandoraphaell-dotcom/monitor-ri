import hashlib
import hmac
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


@dataclass
class State:
    seen: list[str] = field(default_factory=list)
    consecutive_failures: int = 0
    last_heartbeat_date: str | None = None
    sent_since_heartbeat: int = 0
    warned_unknown: list[str] = field(default_factory=list)
    initialized: bool = False
    attempts: dict[str, int] = field(default_factory=dict)


def doc_key(value: str, salt: str) -> str:
    return hmac.new(salt.encode(), value.encode(), hashlib.sha256).hexdigest()


def is_seen(state: State, key: str) -> bool:
    return key in state.seen


def add_seen(state: State, key: str) -> None:
    if key not in state.seen:
        state.seen.append(key)


def prune(state: State, keep: int = 5000) -> None:
    if len(state.seen) > keep:
        state.seen = state.seen[-keep:]
    seen = set(state.seen)
    state.attempts = {k: v for k, v in state.attempts.items() if k not in seen}


def load_state(path: Path) -> State | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    known = {f.name for f in fields(State)}
    try:
        return State(**{k: v for k, v in data.items() if k in known})
    except TypeError:
        return None


def save_state(path: Path, state: State) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(asdict(state), f)
    os.replace(tmp, path)
