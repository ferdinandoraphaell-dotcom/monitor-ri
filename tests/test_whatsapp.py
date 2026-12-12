from urllib.parse import parse_qs, urlparse

import pytest
import requests
import responses

from monitor_ri.whatsapp import CallMeBotSender, SendError

URL = "https://api.callmebot.com/whatsapp.php"


@responses.activate
def test_envia_com_codificacao():
    responses.get(URL, body="Message queued. You will receive it in a few seconds.")
    CallMeBotSender("5511999999999", "k").send("A & B #1 ção 📢\nlinha")
    q = parse_qs(urlparse(responses.calls[0].request.url).query)
    assert q["text"] == ["A & B #1 ção 📢\nlinha"]
    assert q["phone"] == ["5511999999999"] and q["apikey"] == ["k"]


@responses.activate
def test_erro_http_vira_senderror_sem_vazar():
    responses.get(URL, status=500)
    with pytest.raises(SendError) as e:
        CallMeBotSender("55", "segredo").send("texto privado")
    assert "segredo" not in str(e.value) and "texto privado" not in str(e.value)


@responses.activate
def test_corpo_de_erro_com_200_vira_senderror():
    responses.get(URL, body="<p>APIKey is invalid. Please check your apikey</p>")
    with pytest.raises(SendError):
        CallMeBotSender("55", "k").send("oi")


@responses.activate
def test_falha_de_rede_vira_senderror():
    responses.get(URL, body=requests.ConnectionError("sem rede"))
    with pytest.raises(SendError):
        CallMeBotSender("55", "k").send("oi")
