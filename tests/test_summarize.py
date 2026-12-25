import base64
from types import SimpleNamespace

import pytest
from helpers import doc

from monitor_ri.summarize import MAX_PDF_BYTES, MODEL, Summarizer


class FakeAnthropic:
    def __init__(self, reply="", raises=None):
        self._reply, self._raises, self.last_call = reply, raises, None
        self.stop_reason = "end_turn"
        self.messages = self

    def create(self, **kw):
        self.last_call = kw
        if self._raises:
            raise self._raises
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self._reply)],
                               stop_reason=self.stop_reason)


def test_monta_chamada():
    fake = FakeAnthropic(reply="• Algo\n• Outro\n")
    assert Summarizer(fake).summarize(b"%PDF-1.4 abc", doc()) == "• Algo\n• Outro"
    call = fake.last_call
    assert MODEL == "claude-haiku-5-5" and call["model"] == MODEL
    block, prompt = call["messages"][0]["content"]
    assert block["type"] == "document"
    assert block["source"] == {"type": "base64", "media_type": "application/pdf",
                               "data": base64.b64encode(b"%PDF-1.4 abc").decode()}
    assert 'do tipo "Fato Relevante", com o título "Aprovação de dividendos"' in prompt["text"]
    assert "(PETR4)" in prompt["text"] and "Não dê opinião" in prompt["text"]


def test_erro_vira_none():
    assert Summarizer(FakeAnthropic(raises=RuntimeError("x"))).summarize(b"%PDF", doc()) is None


def test_resposta_vazia_vira_none():
    assert Summarizer(FakeAnthropic(reply="  ")).summarize(b"%PDF", doc()) is None


def test_pdf_grande_demais_nao_chama_api():
    fake = FakeAnthropic(reply="• x")
    assert Summarizer(fake).summarize(b"0" * (MAX_PDF_BYTES + 1), doc()) is None
    assert fake.last_call is None


def test_esforco_baixo_e_espaco_de_resposta():
    fake = FakeAnthropic(reply="• x")
    Summarizer(fake).summarize(b"%PDF", doc())
    assert fake.last_call["output_config"] == {"effort": "low"}
    assert fake.last_call["max_tokens"] >= 2000


def test_resposta_cortada_vira_none():
    fake = FakeAnthropic(reply="• Dividendos de R$ 1,2")
    fake.stop_reason = "max_tokens"
    assert Summarizer(fake).summarize(b"%PDF", doc()) is None


@pytest.mark.parametrize("resposta,tipo", [
    ("dividendo", "dividendo"), ("JCP", "JCP"), (" jcp.\n", "JCP"), ("Dividendo e JCP", "dividendo e JCP"),
    ("indefinido", None), ("O valor é JCP", None), ("", None)])
def test_tipo_do_provento(resposta, tipo):
    fake = FakeAnthropic(reply=resposta)
    assert Summarizer(fake).classify_provento(b"%PDF", 0.5) == tipo
    assert "0,5" in fake.last_call["messages"][0]["content"][1]["text"]


def test_tipo_do_provento_com_erro():
    assert Summarizer(FakeAnthropic(raises=RuntimeError("x"))).classify_provento(b"%PDF", 0.5) is None
