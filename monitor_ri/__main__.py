import os
import sys
from collections.abc import Callable, Mapping
from datetime import datetime

import requests

from .config import Config, ConfigError, load_config
from .run import TZ, run_once


def _real_deps(cfg: Config):
    import anthropic

    from .cvm import CvmClient
    from .summarize import Summarizer
    from .whatsapp import CallMeBotSender

    return (CvmClient(), Summarizer(anthropic.Anthropic(api_key=cfg.anthropic_api_key)),
            CallMeBotSender(cfg.callmebot_phone, cfg.callmebot_apikey))


def main(env: Mapping[str, str] | None = None, make_deps: Callable | None = None, now: datetime | None = None) -> int:
    try:
        cfg = load_config(os.environ if env is None else env)
    except ConfigError as e:
        print(f"erro de configuração: {e}")
        return 2
    cvm, summarizer, sender = (make_deps or _real_deps)(cfg)

    def ping() -> None:
        if cfg.healthcheck_url:
            try:
                requests.get(cfg.healthcheck_url, timeout=10)
            except requests.RequestException:
                pass

    stats = run_once(cfg, cvm, summarizer, sender, now or datetime.now(TZ), ping=ping)
    print("execução concluída: " + ", ".join(f"{k}={v}" for k, v in stats.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
