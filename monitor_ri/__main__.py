import os
import sys
from collections.abc import Callable, Mapping
from datetime import datetime

import requests

from .alerts import run_alerts
from .config import Config, ConfigError, load_config
from .radar import run_radar
from .run import TZ, run_once


def _real_deps(cfg: Config):
    import anthropic

    from .cvm import CvmClient
    from .summarize import Summarizer
    from .whatsapp import CallMeBotSender

    return (CvmClient(), Summarizer(anthropic.Anthropic(api_key=cfg.anthropic_api_key, timeout=60, max_retries=1)),
            CallMeBotSender(cfg.callmebot_phone, cfg.callmebot_apikey))


def _real_alert_deps(cfg: Config):
    from .movements import VlmoClient
    from .quotes import YahooClient

    return YahooClient(), VlmoClient()


def main(env: Mapping[str, str] | None = None, make_deps: Callable | None = None, now: datetime | None = None,
         make_alert_deps: Callable | None = None, radar: Callable | None = None) -> int:
    try:
        cfg = load_config(os.environ if env is None else env)
    except ConfigError as e:
        print(f"erro de configuração: {e}")
        return 2
    cvm, summarizer, sender = (make_deps or _real_deps)(cfg)
    if make_deps is None and make_alert_deps is None:
        make_alert_deps, radar = _real_alert_deps, run_radar
    now = now or datetime.now(TZ)
    failed, quotes = False, None

    def ping() -> None:
        if cfg.healthcheck_url:
            try:
                requests.get(cfg.healthcheck_url, timeout=10)
            except requests.RequestException:
                pass

    if make_alert_deps:  # antes dos comunicados, para o aviso de queda sair o quanto antes
        try:
            quotes, vlmo = make_alert_deps(cfg)
            run_alerts(cfg, quotes, cvm, vlmo, sender, now)
        except Exception as e:  # noqa: BLE001 — nunca impede os comunicados
            print(f"erro inesperado nos alertas: {type(e).__name__}")
            failed = True
    try:
        run_once(cfg, cvm, summarizer, sender, now, ping=ping)
    except Exception as e:  # noqa: BLE001 — último recurso: só o tipo, nunca a mensagem (pode ter dados)
        print(f"erro inesperado: {type(e).__name__}")
        return 1
    if radar and quotes:  # por último, para não atrasar comunicados nem avisos de queda
        try:
            radar(cfg, cvm, quotes, summarizer, sender, now)
        except Exception as e:  # noqa: BLE001
            print(f"erro inesperado no radar: {type(e).__name__}")
            failed = True
    # Linha constante de propósito: contagens com horário permitiriam deduzir a carteira (log é público).
    print("execução concluída")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
