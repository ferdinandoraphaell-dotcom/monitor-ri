import base64

from .models import Document

MODEL = "claude-haiku-5-5"
MAX_PDF_BYTES = 30 * 1024 * 1024
MAX_TOKENS = 4000
PROMPT = (
    'Este é um documento que a companhia {name} ({label}) entregou à CVM, do tipo "{doc_type}", '
    'com o título "{title}".\n'
    'Resuma em português, em 3 a 5 tópicos curtos, cada um começando com "• ", o que o documento comunica '
    "ao mercado: o que aconteceu, valores e datas relevantes.\n"
    "Use apenas informações escritas no documento. Copie números, valores e datas exatamente como aparecem. "
    "Não dê opinião nem recomendação de compra ou venda.\n"
    "Responda apenas com os tópicos."
)

KINDS = {"dividendo": "dividendo", "jcp": "JCP", "dividendo e jcp": "dividendo e JCP"}
KIND_PROMPT = (
    "Este documento de uma companhia aberta pode anunciar um provento de R$ {value} bruto por ação "
    "(esse valor pode ser a soma de mais de um provento).\n"
    "Esse provento é dividendo ou juros sobre capital próprio (JCP)? Use apenas o que está escrito no documento.\n"
    "Responda só com uma destas opções: dividendo | JCP | dividendo e JCP | indefinido"
)


class Summarizer:
    def __init__(self, client):
        self._client = client

    def summarize(self, pdf: bytes, doc: Document) -> str | None:
        if len(pdf) > MAX_PDF_BYTES:
            return None
        prompt = PROMPT.format(name=doc.company.name, label=doc.company.label, doc_type=doc.doc_type,
                               title=doc.title)
        return self._ask(pdf, prompt)

    def classify_provento(self, pdf: bytes, value: float) -> str | None:
        """Só o tipo do provento; valores e datas nunca vêm da IA."""
        if len(pdf) > MAX_PDF_BYTES:
            return None
        answer = self._ask(pdf, KIND_PROMPT.format(value=f"{value:.11f}".rstrip("0").rstrip(".").replace(".", ",")))
        return KINDS.get((answer or "").strip(" .\n").lower())

    def _ask(self, pdf: bytes, prompt: str) -> str | None:
        try:
            resp = self._client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": [
                    {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                    "data": base64.b64encode(pdf).decode()}},
                    {"type": "text", "text": prompt},
                ]}],
            )
            if getattr(resp, "stop_reason", None) != "end_turn":
                return None
            text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
        except Exception:  # noqa: BLE001 — qualquer falha da IA vira "resumo indisponível"
            return None
        return text or None
