from typing import Protocol

import requests

CALLMEBOT_URL = "https://api.callmebot.com/whatsapp.php"
_ERROR_MARKERS = ("invalid", "error", "not allowed", "blocked")


class SendError(Exception):
    pass


class Sender(Protocol):
    def send(self, text: str) -> None: ...


class CallMeBotSender:
    def __init__(self, phone: str, apikey: str, session: requests.Session | None = None, timeout: float = 30):
        self._phone = phone
        self._apikey = apikey
        self._session = session or requests.Session()
        self._timeout = timeout

    def send(self, text: str) -> None:
        try:
            r = self._session.get(CALLMEBOT_URL, params={"phone": self._phone, "text": text, "apikey": self._apikey},
                                  timeout=self._timeout)
        except requests.RequestException as e:
            raise SendError(f"falha de rede no CallMeBot ({type(e).__name__})") from None
        if r.status_code != 200:
            raise SendError(f"CallMeBot respondeu HTTP {r.status_code}")
        if any(m in r.text.lower() for m in _ERROR_MARKERS):
            raise SendError("CallMeBot recusou a mensagem")
