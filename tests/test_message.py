from helpers import doc

from monitor_ri.message import (MAX_LEN, format_document, format_failure, format_heartbeat, format_recovery,
                                format_started, format_unknown)


def test_formato_completo():
    msg = format_document(doc(), "• Dividendos de R$ 1,20")
    assert msg == (
        "📢 PETR4 · Fato Relevante\n"
        "Aprovação de dividendos\n"
        "11/12/2026 19:42\n"
        "\n"
        "• Dividendos de R$ 1,20\n"
        "\n"
        "📄 Documento original: https://exemplo/doc.pdf"
    )


def test_sem_resumo():
    assert "(resumo indisponível)" in format_document(doc(), None)


def test_truncado_preserva_link():
    msg = format_document(doc(), "• " + "x" * 10_000)
    assert len(msg) <= MAX_LEN
    assert msg.startswith("📢 PETR4 · Fato Relevante\nAprovação de dividendos\n")
    assert msg.endswith("📄 Documento original: https://exemplo/doc.pdf")
    assert "…" in msg


def test_titulo_enorme_ainda_preserva_link():
    msg = format_document(doc(title="T" * 5000), "• ok")
    assert len(msg) <= MAX_LEN
    assert msg.endswith("📄 Documento original: https://exemplo/doc.pdf")


def test_rotulo_dois_tickers():
    assert format_document(doc(tickers=("PETR3", "PETR4")), None).startswith("📢 PETR3/PETR4 ·")


def test_mensagens_de_saude():
    assert format_heartbeat(2) == "✅ Monitor RI ativo · 2 documento(s) enviado(s) desde o último aviso."
    assert format_failure(6) == ("⚠️ Monitor RI: não consigo consultar a CVM há cerca de 1h "
                                 "(6 tentativas seguidas). Continuo tentando.")
    assert format_recovery() == "✅ Monitor RI voltou a consultar a CVM normalmente."
    assert format_started(3) == ("🔔 Monitor RI iniciado. Acompanhando 3 empresa(s). Comunicados anteriores "
                                 "foram ignorados; você receberá apenas os novos.")
    assert format_unknown(["HGLG11", "XPTO3"]) == (
        "⚠️ Monitor RI: não encontrei estes tickers entre as companhias abertas e não vou acompanhá-los: "
        "HGLG11, XPTO3. FIIs, ETFs e BDRs não são monitorados.")
