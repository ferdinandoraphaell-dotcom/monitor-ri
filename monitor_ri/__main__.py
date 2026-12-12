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

    return (CvmClient(), Summarizer(anthropic.Anthropic(api_key=cfg.anthropic_api_key, timeout=60, max_retries=1)),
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

    try:
        run_once(cfg, cvm, summarizer, sender, now or datetime.now(TZ), ping=ping)
    except Exception as e:  # noqa: BLE001 — último recurso: só o tipo, nunca a mensagem (pode ter dados)
        print(f"erro inesperado: {type(e).__name__}")
        return 1
    # Linha constante de propósito: contagens com horário permitiriam deduzir a carteira (log é público).
    print("execução concluída")
    return 0


if __name__ == "__main__":
    sys.exit(main())
