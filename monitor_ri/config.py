import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DOC_TYPES = ["Fato Relevante", "Comunicado ao Mercado", "Aviso aos Acionistas"]
REQUIRED = ["TICKERS", "ANTHROPIC_API_KEY", "CALLMEBOT_PHONE", "CALLMEBOT_APIKEY", "STATE_SALT"]


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    tickers: list[str]
    doc_types: list[str]
    anthropic_api_key: str
    callmebot_phone: str
    callmebot_apikey: str
    state_salt: str
    state_path: Path
    healthcheck_url: str | None
    drop_day_pct: float = 4.0
    drop_2d_pct: float = 5.0
    radar_min_pct: float = 2.0
    radar_min_volume: float = 5_000_000.0


def _split(value: str) -> list[str]:
    return [p.strip() for p in value.split(",") if p.strip()]


def _number(env: Mapping[str, str], name: str, default: float, limit: float = 100) -> float:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw.replace(",", "."))
    except ValueError:
        value = 0.0
    if not 0 < value < limit:
        raise ConfigError(f"número inválido: {name}")
    return value


def _radar_number(env: Mapping[str, str], name: str, default: float, limit: float = 100) -> float:
    """Aceita 2,5%, 5.000.000 e R$; valor inválido volta ao padrão, pois o radar não pode parar o monitor."""
    text = env.get(name, "").replace("R$", "").replace("%", "").strip()
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", text):
        text = text.replace(".", "")
    try:
        return _number({name: text}, name, default, limit)
    except ConfigError:
        print(f"aviso: {name} inválido, usando o valor padrão")
        return default


def load_config(env: Mapping[str, str]) -> Config:
    missing = [k for k in REQUIRED if not env.get(k, "").strip()]
    if missing:
        raise ConfigError(f"variável ausente ou vazia: {', '.join(missing)}")
    tickers = list(dict.fromkeys(t.upper() for t in _split(env["TICKERS"])))
    if not tickers:
        raise ConfigError("variável ausente ou vazia: TICKERS")
    doc_types = _split(env.get("DOC_TYPES", "")) or list(DEFAULT_DOC_TYPES)
    return Config(
        tickers=tickers,
        doc_types=doc_types,
        anthropic_api_key=env["ANTHROPIC_API_KEY"].strip(),
        callmebot_phone=env["CALLMEBOT_PHONE"].strip(),
        callmebot_apikey=env["CALLMEBOT_APIKEY"].strip(),
        state_salt=env["STATE_SALT"],
        state_path=Path(env.get("STATE_PATH", "").strip() or "state/state.json"),
        healthcheck_url=env.get("HEALTHCHECK_URL", "").strip() or None,
        drop_day_pct=_number(env, "DROP_DAY_PCT", 4.0),
        drop_2d_pct=_number(env, "DROP_2D_PCT", 5.0),
        radar_min_pct=_radar_number(env, "RADAR_MIN_PCT", 2.0),
        radar_min_volume=_radar_number(env, "RADAR_MIN_VOLUME", 5_000_000.0, limit=float("inf")),
    )
