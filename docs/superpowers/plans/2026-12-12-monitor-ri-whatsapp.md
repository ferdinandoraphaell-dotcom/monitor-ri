# Monitor de comunicados de RI → WhatsApp — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A cada ~10 min, buscar na CVM os comunicados novos das empresas escolhidas pelo usuário e mandar no WhatsApp dele aviso + resumo por IA + link do PDF.

**Architecture:** Um pacote Python (`monitor_ri`) com uma função `run_once` que orquestra módulos pequenos e injetáveis (fonte CVM, resumo, envio, estado). Roda via GitHub Actions (cron) em repositório público, com estado no cache do Actions; o mesmo comando roda num servidor comum se a CVM bloquear o GitHub.

**Tech Stack:** Python 3.12, `requests`, `anthropic`, `pytest`, `responses` (mock HTTP), GitHub Actions, CallMeBot, healthchecks.io.

**Spec:** `docs/superpowers/specs/2026-12-11-monitor-ri-whatsapp-design.md` (leia junto com este plano).

Raiz do projeto: `c:\Users\COMPUTADOR\Desktop\AGENTES DE IA\monitor-ri\` — todos os caminhos abaixo são relativos a ela.

## Global Constraints

- Monitorar só tickers de companhias abertas (Empresas.NET); sem FIIs, ETFs, BDRs.
- Frequência: cron `*/10 * * * *`; janela de busca: últimas 24h.
- Tipos padrão (`DOC_TYPES`): `Fato Relevante,Comunicado ao Mercado,Aviso aos Acionistas`; comparação sem diferenciar maiúsculas/acentos.
- Resumo: modelo `claude-haiku-5-5`, em português, 3 a 5 tópicos começando com `• `.
- Toda mensagem de documento contém o link do PDF original, mesmo truncada.
- Fuso de exibição e de regras de horário: `America/Sao_Paulo`; data/hora exibida `dd/mm/aaaa HH:MM`.
- **Logs silenciosos:** nada de tickers, nomes de empresa, títulos, IDs ou URLs em stdout/stderr — apenas contagens e tipos de erro.
- Estado: hashes HMAC-SHA256 com `STATE_SALT`; nunca commitado; arquivo `state/state.json` (caminho via `STATE_PATH`).
- Falha de consulta à CVM **não** falha o workflow (exit 0); só erro de configuração ou exceção inesperada sai com código ≠ 0 (evita e-mail do GitHub a cada 10 min).
- Segredos/variáveis (todos em GitHub Secrets): `TICKERS`, `ANTHROPIC_API_KEY`, `CALLMEBOT_PHONE`, `CALLMEBOT_APIKEY`, `STATE_SALT`, `HEALTHCHECK_URL` (opcional); `DOC_TYPES` opcional.
- O código não pode depender de nada específico do GitHub Actions: `python -m monitor_ri` precisa rodar igual num cron de servidor.

## Review Focus

1. **Mesma empresa com dois tickers** (ex.: `PETR3,PETR4`): um documento deve gerar **uma** mensagem, rotulada `PETR3/PETR4` — teste em Task 6.
2. **Vários documentos novos de uma vez** (ex.: 8 no fim do dia) e falha de envio no meio: os enviados ficam marcados, os não enviados são reenviados na próxima execução, sem duplicar — teste em Task 8.
3. **Ticker digitado com espaço/minúscula** (`" petr4, vale3 "`): deve funcionar igual a `PETR4,VALE3` — teste em Task 2.
4. **Resumo enorme ou com caracteres especiais** (`&`, `#`, emojis, acentos) no envio pelo CallMeBot: a mensagem chega íntegra (URL-encoding correto) e o link nunca é cortado — testes em Tasks 4 e 5.
5. **Mensagens de saúde repetidas**: alerta de falha, ticker desconhecido e "monitor ativo" saem uma única vez por ocorrência/dia, não a cada 10 min — testes em Task 8.

---

### Task 1: Esqueleto do projeto + investigação da fonte CVM (bloqueante)

Esta tarefa decide o endpoint real e confirma se o GitHub Actions alcança a fonte. Nada do módulo `cvm.py` é escrito antes dela.

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `monitor_ri/__init__.py`, `tools/probe_cvm.py`, `.github/workflows/probe.yml`, `docs/fonte-cvm.md`
- Create (fixtures gravadas de respostas reais): `tests/fixtures/cvm_lista.*`, `tests/fixtures/cvm_empresas.*`, `tests/fixtures/documento.pdf`

**Interfaces:**
- Produces: `docs/fonte-cvm.md` com: URL(s) e parâmetros para listar documentos IPE por empresa e período; campos de cada documento (ID único, categoria, título/assunto, data de entrega, URL do PDF); como mapear ticker → código CVM (qual fonte, ex.: cadastro B3 de empresas listadas); limites de taxa observados; **resultado do teste a partir do GitHub Actions (acessível / bloqueado)**; limite de tamanho de mensagem do CallMeBot.

- [ ] **Step 1:** `git init` em `monitor-ri/`, criar `pyproject.toml` (pacote `monitor_ri`, Python ≥3.12, deps `requests`, `anthropic`; dev `pytest`, `responses`) e `.gitignore` (`state/`, `.venv/`, `__pycache__/`, `.env`). Verificar Python: `python --version` → 3.12+ (se ausente, instalar via `winget install Python.Python.3.12`).
- [ ] **Step 2:** Investigar candidatos na ordem: consulta do RAD/Empresas.NET usada por `www.rad.cvm.gov.br/ENET/frmConsultaExternaCVM.aspx` (inspecionar as requisições que a página faz); Plantão de Notícias da B3; dados abertos IPE (`dados.cvm.gov.br`, só como referência de campos). Escolher o que dá documentos novos em minutos.
- [ ] **Step 3:** Escrever `tools/probe_cvm.py` que, para `PETR4` e `VALE3`, resolve o código CVM, lista documentos das últimas 72h e baixa um PDF; imprime só contagens e status HTTP. Rodar localmente; salvar respostas como fixtures.
- [ ] **Step 4:** Criar `.github/workflows/probe.yml` (`workflow_dispatch`, roda `python tools/probe_cvm.py`). O repositório precisa existir no GitHub: checar `gh auth status`; se não houver `gh`/login, **pausar e pedir ao usuário** para criar a conta/repositório público `monitor-ri` (passo a passo curto) e fazer `git push`. Rodar o workflow e ler o resultado.
- [ ] **Step 5:** Registrar tudo em `docs/fonte-cvm.md`. **Se bloqueado no GitHub:** avisar o usuário que, conforme aprovado, a execução irá para um servidor no Brasil (~R$20–40/mês) — Task 9 usa a variante "servidor". Commit:

```bash
git add -A && git commit -m "chore: esqueleto do projeto e investigação da fonte CVM"
```

---

### Task 2: Modelos e configuração

**Files:**
- Create: `monitor_ri/models.py`, `monitor_ri/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) Company(tickers: tuple[str, ...], name: str, cvm_code: str)` com propriedade `label -> str` (`"/".join(tickers)`)
  - `@dataclass(frozen=True) Document(doc_id: str, company: Company, doc_type: str, title: str, published_at: datetime, url: str)` (`published_at` com tz)
  - `@dataclass(frozen=True) Config(tickers: list[str], doc_types: list[str], anthropic_api_key: str, callmebot_phone: str, callmebot_apikey: str, state_salt: str, state_path: Path, healthcheck_url: str | None)`
  - `load_config(env: Mapping[str, str]) -> Config`; `class ConfigError(Exception)`
  - `DEFAULT_DOC_TYPES = ["Fato Relevante", "Comunicado ao Mercado", "Aviso aos Acionistas"]`

- [ ] **Step 1: Testes que falham**

```python
def test_tickers_normalizados():
    cfg = load_config(env_base(TICKERS=" petr4, vale3 ,,ITUB4 "))
    assert cfg.tickers == ["PETR4", "VALE3", "ITUB4"]

def test_doc_types_padrao():
    assert load_config(env_base()).doc_types == DEFAULT_DOC_TYPES

def test_segredo_obrigatorio_ausente():
    env = env_base(); del env["CALLMEBOT_APIKEY"]
    with pytest.raises(ConfigError, match="CALLMEBOT_APIKEY"):
        load_config(env)

def test_tickers_vazio_e_erro():
    with pytest.raises(ConfigError):
        load_config(env_base(TICKERS=" , "))

def test_state_path_padrao():
    assert load_config(env_base()).state_path == Path("state/state.json")

def test_erro_de_config_nao_vaza_valores():
    env = env_base(TICKERS="")
    with pytest.raises(ConfigError) as e:
        load_config(env)
    assert env["ANTHROPIC_API_KEY"] not in str(e.value)
```

(`env_base(**over)` é um helper no teste com todas as chaves obrigatórias preenchidas.)

- [ ] **Step 2:** `python -m pytest tests/test_config.py -v` → FAIL (import).
- [ ] **Step 3:** Implementar `models.py` e `config.py`. `HEALTHCHECK_URL` vazio → `None`.
- [ ] **Step 4:** `python -m pytest tests/test_config.py -v` → PASS.
- [ ] **Step 5:** `git commit -am "feat: modelos e configuração"` (adicionar arquivos novos antes).

---

### Task 3: Estado persistente

**Files:**
- Create: `monitor_ri/state.py`
- Test: `tests/test_state.py`

**Interfaces:**
- Produces:
  - `@dataclass State(seen: list[str] = [], consecutive_failures: int = 0, last_heartbeat_date: str | None = None, sent_since_heartbeat: int = 0, warned_unknown: list[str] = [])` (usar `field(default_factory=list)`; `seen` em ordem de inserção)
  - `add_seen(state: State, key: str) -> None` (ignora repetido) e `is_seen(state: State, key: str) -> bool`
  - `doc_key(value: str, salt: str) -> str` — HMAC-SHA256 hex
  - `load_state(path: Path) -> State | None` — `None` se o arquivo não existe (= primeira execução ou cache perdido); JSON corrompido também → `None`; campos ausentes no JSON assumem o padrão (ex.: `{"seen": []}` é válido)
  - `save_state(path: Path, state: State) -> None` — cria diretório; escrita atômica (arquivo temporário + `os.replace`)
  - `prune(state: State, keep: int = 5000) -> None` — mantém as `keep` chaves mais recentes

- [ ] **Step 1: Testes que falham**

```python
def test_doc_key_depende_do_sal():
    assert doc_key("123", "a") != doc_key("123", "b")
    assert "123" not in doc_key("123", "a")

def test_ida_e_volta(tmp_path):
    p = tmp_path / "s" / "state.json"
    s = State(seen=["x"], consecutive_failures=2, last_heartbeat_date="2026-12-12")
    save_state(p, s)
    assert load_state(p) == s

def test_arquivo_ausente_e_none(tmp_path):
    assert load_state(tmp_path / "nao.json") is None

def test_json_corrompido_e_none(tmp_path):
    p = tmp_path / "state.json"; p.write_text("{quebrado")
    assert load_state(p) is None

def test_prune_mantem_os_mais_recentes():
    s = State()
    for i in range(10): add_seen(s, f"k{i}")
    add_seen(s, "k9")
    prune(s, keep=3)
    assert s.seen == ["k7", "k8", "k9"]
```

- [ ] **Step 2:** `python -m pytest tests/test_state.py -v` → FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** `python -m pytest tests/test_state.py -v` → PASS.
- [ ] **Step 5:** Commit `feat: estado com hashes salgados`.

---

### Task 4: Formatação das mensagens

**Files:**
- Create: `monitor_ri/message.py`
- Test: `tests/test_message.py`

**Interfaces:**
- Consumes: `Document`, `Company` (Task 2)
- Produces:
  - `MAX_LEN: int` — valor de `docs/fonte-cvm.md` (limite do CallMeBot); se não determinado, `1500`
  - `format_document(doc: Document, summary: str | None) -> str`
  - `format_heartbeat(sent: int) -> str`, `format_failure(attempts: int) -> str`, `format_recovery() -> str`, `format_started(n_companies: int) -> str`, `format_unknown(tickers: list[str]) -> str`

Texto exato (spec):

```
📢 {company.label} · {doc_type}
{title}
{dd/mm/aaaa HH:MM em America/Sao_Paulo}

{summary  |  "(resumo indisponível)"}

📄 Documento original: {url}
```

Mensagens de saúde (texto exato):
- heartbeat: `✅ Monitor RI ativo · {n} documento(s) enviado(s) desde o último aviso.`
- falha: `⚠️ Monitor RI: não consigo consultar a CVM há cerca de 1h ({n} tentativas seguidas). Continuo tentando.`
- recuperação: `✅ Monitor RI voltou a consultar a CVM normalmente.`
- início: `🔔 Monitor RI iniciado. Acompanhando {n} empresa(s). Comunicados anteriores foram ignorados; você receberá apenas os novos.`
- desconhecidos: `⚠️ Monitor RI: não encontrei estes tickers entre as companhias abertas e não vou acompanhá-los: {A, B}. FIIs, ETFs e BDRs não são monitorados.`

- [ ] **Step 1: Testes que falham**

```python
def test_formato_completo():
    msg = format_document(doc(published_at=datetime(2026,12,11,22,42,tzinfo=UTC)), "• Dividendos de R$ 1,20")
    assert msg.splitlines()[0] == "📢 PETR4 · Fato Relevante"
    assert "11/12/2026 19:42" in msg
    assert msg.endswith("📄 Documento original: https://exemplo/doc.pdf")

def test_sem_resumo():
    assert "(resumo indisponível)" in format_document(doc(), None)

def test_truncado_preserva_link():
    msg = format_document(doc(), "• " + "x" * 10_000)
    assert len(msg) <= MAX_LEN
    assert msg.endswith("📄 Documento original: https://exemplo/doc.pdf")
    assert "…" in msg

def test_rotulo_dois_tickers():
    assert format_document(doc(tickers=("PETR3","PETR4")), None).startswith("📢 PETR3/PETR4 ·")
```

- [ ] **Step 2:** `python -m pytest tests/test_message.py -v` → FAIL.
- [ ] **Step 3:** Implementar (truncar o resumo, nunca cabeçalho nem link; usar `zoneinfo`; no Windows adicionar dep `tzdata`).
- [ ] **Step 4:** → PASS.
- [ ] **Step 5:** Commit `feat: formatação das mensagens`.

---

### Task 5: Envio pelo CallMeBot

**Files:**
- Create: `monitor_ri/whatsapp.py`
- Test: `tests/test_whatsapp.py`

**Interfaces:**
- Produces:
  - `class Sender(Protocol): def send(self, text: str) -> None`
  - `class SendError(Exception)`
  - `class CallMeBotSender(phone: str, apikey: str, session: requests.Session | None = None, timeout: float = 30)` — `GET https://api.callmebot.com/whatsapp.php` com `params={"phone","text","apikey"}` (deixar o `requests` codificar); status ≠ 200 ou corpo indicando erro → `SendError`; exceções de rede → `SendError`. A mensagem de `SendError` não inclui `text` nem `apikey`.

- [ ] **Step 1: Testes que falham** (com `responses`)

```python
@responses.activate
def test_envia_com_codificacao():
    responses.get("https://api.callmebot.com/whatsapp.php", body="Message queued")
    CallMeBotSender("5511999999999", "k").send("A & B #1 ção 📢")
    q = parse_qs(urlparse(responses.calls[0].request.url).query)
    assert q["text"] == ["A & B #1 ção 📢"]

@responses.activate
def test_erro_http_vira_senderror_sem_vazar():
    responses.get("https://api.callmebot.com/whatsapp.php", status=500)
    with pytest.raises(SendError) as e:
        CallMeBotSender("55", "segredo").send("texto privado")
    assert "segredo" not in str(e.value) and "texto privado" not in str(e.value)
```

- [ ] **Step 2:** → FAIL. **Step 3:** Implementar (confirmar em `docs/fonte-cvm.md`/doc do CallMeBot qual corpo indica erro com status 200). **Step 4:** → PASS. **Step 5:** Commit `feat: envio via CallMeBot`.

---

### Task 6: Cliente da CVM

**Files:**
- Create: `monitor_ri/cvm.py`
- Test: `tests/test_cvm.py` (usa as fixtures da Task 1 via `responses`)

**Interfaces:**
- Consumes: `Company`, `Document` (Task 2); endpoints de `docs/fonte-cvm.md`
- Produces: `class CvmClient(session: requests.Session | None = None, timeout: float = 30)` com:
  - `resolve_tickers(tickers: list[str]) -> tuple[list[Company], list[str]]` — agrupa tickers da mesma empresa num `Company` (ordem de `tickers` preservada); devolve também os não encontrados
  - `list_documents(companies: list[Company], doc_types: list[str], since: datetime) -> list[Document]` — filtra tipo (sem acento/caixa), dedup por `doc_id`, ordena por `published_at` crescente
  - `download_pdf(doc: Document) -> bytes`
  - `class SourceError(Exception)` — qualquer falha de rede/HTTP/formato inesperado

- [ ] **Step 1: Testes que falham**

```python
def test_resolve_agrupa_mesma_empresa(cvm_mock):
    companies, unknown = CvmClient().resolve_tickers(["PETR3", "PETR4", "XPTO11"])
    assert [c.label for c in companies] == ["PETR3/PETR4"]
    assert unknown == ["XPTO11"]

def test_lista_filtra_tipo_e_ordena(cvm_mock):
    docs = CvmClient().list_documents([petr], ["fato relevante"], since=...)
    assert docs and all(d.doc_type == "Fato Relevante" for d in docs)
    assert docs == sorted(docs, key=lambda d: d.published_at)
    assert all(d.published_at.tzinfo for d in docs)

def test_falha_http_vira_sourceerror(cvm_mock_500):
    with pytest.raises(SourceError):
        CvmClient().list_documents([petr], DEFAULT_DOC_TYPES, since=...)
```

Valores esperados concretos (IDs, títulos) vêm das fixtures gravadas — preencher nas asserções.

- [ ] **Step 2:** → FAIL. **Step 3:** Implementar conforme `docs/fonte-cvm.md`; cache do mapeamento ticker→empresa dentro da execução (uma consulta por execução). **Step 4:** → PASS. **Step 5:** Commit `feat: cliente da CVM`.

---

### Task 7: Resumo por IA

**Files:**
- Create: `monitor_ri/summarize.py`
- Test: `tests/test_summarize.py`

**Interfaces:**
- Produces: `class Summarizer(client: anthropic.Anthropic)` com `summarize(pdf: bytes, doc: Document) -> str | None` — envia o PDF como bloco `document` (base64, `application/pdf`) + o prompt abaixo; `model="claude-haiku-5-5"`, `max_tokens=500`. Qualquer exceção, resposta vazia ou PDF > 30 MB → `None` (sem relançar).

Prompt (texto exato):

```
Este é um documento que a companhia {company.name} ({company.label}) entregou à CVM, do tipo "{doc_type}", com o título "{title}".
Resuma em português, em 3 a 5 tópicos curtos, cada um começando com "• ", o que o documento comunica ao mercado: o que aconteceu, valores e datas relevantes.
Use apenas informações escritas no documento. Copie números, valores e datas exatamente como aparecem. Não dê opinião nem recomendação de compra ou venda.
Responda apenas com os tópicos.
```

- [ ] **Step 1: Testes que falham** (cliente falso que grava a chamada)

```python
def test_monta_chamada():
    fake = FakeAnthropic(reply="• Algo\n• Outro")
    assert Summarizer(fake).summarize(b"%PDF-1.4...", doc()) == "• Algo\n• Outro"
    call = fake.last_call
    assert call["model"] == "claude-haiku-5-5"
    assert call["messages"][0]["content"][0]["type"] == "document"

def test_erro_vira_none():
    assert Summarizer(FakeAnthropic(raises=RuntimeError())).summarize(b"x", doc()) is None
```

- [ ] **Step 2:** → FAIL. **Step 3:** Implementar. **Step 4:** → PASS.
- [ ] **Step 5:** Teste manual único com chave real e `tests/fixtures/documento.pdf`: `python -c "..."` imprime 3–5 tópicos coerentes com o PDF. Commit `feat: resumo por IA`.

---

### Task 8: Orquestração `run_once` e regras de saúde

**Files:**
- Create: `monitor_ri/run.py`, `monitor_ri/__main__.py`
- Test: `tests/test_run.py` (fakes de CvmClient, Summarizer, Sender; relógio injetado)

**Interfaces:**
- Consumes: tudo das Tasks 2–7
- Produces:
  - `run_once(cfg: Config, cvm: CvmClient, summarizer: Summarizer, sender: Sender, now: datetime, ping: Callable[[], None] = lambda: None) -> None`
  - `main() -> int` em `__main__.py`: `load_config(os.environ)`, monta dependências reais, `ping` = GET em `HEALTHCHECK_URL` (falha do ping é ignorada), chama `run_once`, imprime uma linha só com contagens; `ConfigError` → imprime o nome da variável faltante e retorna 2.

Regras (em ordem, numa execução):
1. `state = load_state(path)`; `primeira = state is None`.
2. `resolve_tickers`. Desconhecidos: se `doc_key(",".join(sorted(unknown)))` ∉ `warned_unknown` → enviar `format_unknown`, registrar.
3. `list_documents(since=now-24h)`. Em `SourceError`: `consecutive_failures += 1`; se `== 6` enviar `format_failure(6)`; salvar e terminar (sem ping, sem exceção).
4. Sucesso na busca: se `consecutive_failures >= 6` enviar `format_recovery()`; zerar; chamar `ping()`.
5. Se `primeira`: marcar todos como vistos, enviar `format_started(len(companies))`, salvar, terminar.
6. Para cada doc novo (ordem crescente): `download_pdf` (falha → resumo `None`) → `summarize` → `sender.send(format_document(...))`. `SendError` → não marcar, seguir para o próximo. Sucesso → marcar, `sent_since_heartbeat += 1`. Pausa de 5 s entre envios (injetável; 0 nos testes).
7. Heartbeat: se hora local ≥ 08:00 e `last_heartbeat_date != hoje` → enviar `format_heartbeat(sent_since_heartbeat)`, zerar contador, gravar a data.
8. `prune`, `save_state` (sempre, inclusive após falhas parciais).

- [ ] **Step 1: Testes que falham**

```python
def test_primeira_execucao_nao_envia_historico(): ...
    # 3 docs na fonte, sem estado → 1 mensagem (início), 3 vistos
def test_doc_novo_enviado_uma_vez(): ...
    # 2 execuções seguidas com o mesmo doc → 1 mensagem de documento
def test_falha_de_envio_reenvia_depois(): ...
    # 3 docs, sender falha no 2º → enviados 1º e 3º; próxima execução envia só o 2º
def test_resumo_falha_envia_sem_resumo(): ...
    # summarizer → None ⇒ mensagem contém "(resumo indisponível)" e o link
def test_alerta_falha_so_na_sexta(): ...
    # 8 execuções com SourceError ⇒ exatamente 1 format_failure; 9ª ok ⇒ 1 format_recovery; ping só na 9ª
def test_desconhecido_avisado_uma_vez(): ...
    # 3 execuções com XPTO11 ⇒ 1 format_unknown
def test_heartbeat_diario(): ...
    # execuções 07:50, 08:00, 08:10, e 08:00 do dia seguinte ⇒ 2 heartbeats
def test_dois_tickers_uma_mensagem(): ...
    # PETR3,PETR4 e 1 doc ⇒ 1 mensagem começando "📢 PETR3/PETR4"
def test_logs_silenciosos(capsys): ...
    # main() com fakes ⇒ stdout/stderr não contém ticker, título, URL nem doc_id
```

Cada teste afirma a lista exata de textos que o `FakeSender` recebeu.

- [ ] **Step 2:** `python -m pytest tests/test_run.py -v` → FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** `python -m pytest -v` (suíte inteira) → PASS.
- [ ] **Step 5:** Commit `feat: orquestração e regras de saúde`.

---

### Task 9: Agendamento, guia de instalação e teste de ponta a ponta

**Files:**
- Create: `.github/workflows/monitor.yml`, `.github/workflows/keepalive.yml`, `.github/workflows/tests.yml`, `docs/GUIA-INSTALACAO.md`
- Delete: `.github/workflows/probe.yml` (e `tools/probe_cvm.py` pode ficar)
- Variante servidor (só se Task 1 apontou bloqueio): `deploy/cron.txt` e seção no guia

**Interfaces:**
- Consumes: `python -m monitor_ri` (Task 8)

`monitor.yml`:
- `on: schedule: cron "*/10 * * * *"` + `workflow_dispatch`; `concurrency: {group: monitor, cancel-in-progress: false}`; `permissions: contents: read`.
- Passos: checkout → setup-python 3.12 (com cache de pip) → `pip install .` → `actions/cache/restore` (`path: state`, `key: state-${{ github.run_id }}`, `restore-keys: state-`) → `python -m monitor_ri` com segredos no `env` → `actions/cache/save` com `if: always()` e a mesma `key`.
- Nenhum passo imprime variáveis ou o conteúdo de `state/`.

`keepalive.yml`: semanal; `permissions: actions: write`; `gh api -X PUT repos/${{ github.repository }}/actions/workflows/monitor.yml/enable` e o mesmo para `keepalive.yml` (sem commits).

`tests.yml`: `pytest` em push.

`docs/GUIA-INSTALACAO.md` (português, para leigo, passos numerados): conta GitHub e repositório público; ativar CallMeBot (enviar a mensagem de ativação ao bot e anotar a apikey); chave da API da Anthropic; gerar `STATE_SALT` (comando pronto); criar os Secrets; conta healthchecks.io com período 10 min e tolerância 60 min, e URL em `HEALTHCHECK_URL`; conferir que e-mails de falha do Actions estão ativos; **como editar a lista de empresas** (Settings → Secrets → `TICKERS` → `PETR4,VALE3,ITUB4`); como rodar manualmente (`Run workflow`).

- [ ] **Step 1:** Criar os workflows e o guia; `git push`.
- [ ] **Step 2:** Com o usuário, seguir o guia e cadastrar os Secrets com o número dele.
- [ ] **Step 3:** Rodar `monitor.yml` manualmente → chega no WhatsApp a mensagem "🔔 Monitor RI iniciado…"; o log do Actions mostra só contagens.
- [ ] **Step 4:** Teste de documento real, local: criar `state/state.json` com `{"seen": []}` (estado existente e vazio ⇒ não é "primeira execução"), definir as variáveis na sessão do PowerShell (`$env:NOME = "..."`), com `TICKERS` de uma empresa que publicou algo nas últimas 24h e rodar `python -m monitor_ri` → chega no WhatsApp ao menos uma mensagem completa (cabeçalho, data, resumo em tópicos, link). Rodar de novo → nada é reenviado. Apagar o `state/` local.
- [ ] **Step 5:** Confirmar após ~30 min que as execuções agendadas aparecem a cada ~10 min e que o healthchecks.io está "up". Commit `feat: agendamento e guia de instalação`.
