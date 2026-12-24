# Movimentação de controladores e diretoria — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Avisar no WhatsApp, durante o pregão, quando uma ação acompanhada cair 4% no dia ou 5% em 2 pregões, junto com as negociações de controladores, conselho e diretoria; e resumir essas negociações uma vez por mês.

**Architecture:** Novos módulos no pacote `monitor_ri`: cotações (`quotes.py`), dados VLMO da CVM (`movements.py`), textos (`alert_messages.py`) e orquestração (`alerts.py`). `__main__` roda os alertas antes de `run_once`, isolados por `try` e com estado em arquivo próprio. O código atual de comunicados não muda de comportamento.

**Tech Stack:** Python ≥3.12, `requests`, `zipfile`/`csv` da biblioteca padrão, `pytest`, `responses`, GitHub Actions, CallMeBot.

**Spec:** `docs/superpowers/specs/2026-12-24-movimentacao-diretoria-design.md`

## Global Constraints

- Só quedas: **4% ou mais no dia** ou **5% ou mais em 2 pregões** (inclusive o valor exato). Configurável por `DROP_DAY_PCT` e `DROP_2D_PCT`; vazio = padrão.
- No máximo **um aviso por dia para cada empresa** (`PETR3` e `PETR4` são a mesma: chave = 4 primeiras letras).
- Fuso `America/Sao_Paulo`. Checagem ao vivo: seg–sex, 10:00–18:29. Checagem final: a partir de 18:30, pela mínima do dia. Desistência com aviso de falha: a partir de 22:00.
- Cotação que não seja de hoje nunca gera aviso.
- Mensagens com no máximo `MAX_LEN = 1500`, sem cortar o link nem o alerta de defasagem dos dados.
- Repositório e logs públicos: sem tickers, empresas, preços ou URLs em stdout/stderr; no estado, só chaves HMAC com `STATE_SALT`. Fixtures e exemplos usam empresas genéricas, nunca a lista do usuário.
- Sem IA nos números e sem recomendação de compra ou venda.
- Nenhuma dependência nova. Não depender de recursos do GitHub Actions no código Python.
- `git push`, merge na `main` e mudanças no GitHub só com autorização do usuário.

## Review Focus

1. **Envio falha e o preço se recupera antes da nova tentativa:** a checagem final, pela mínima, ainda avisa. Teste na Task 5.
2. **Feriado ou ação sem negócio hoje:** nenhum aviso e nenhuma mensagem de falha. Teste na Task 5.
3. **Queda causada por provento ou desdobramento:** o aviso informa isso. Testes nas Tasks 2 e 4.
4. **Formulário reapresentado pela empresa:** as negociações não são somadas duas vezes. Teste na Task 3.
5. **Um ticker inválido na lista:** os outros continuam funcionando, e o usuário é avisado uma vez. Teste na Task 5.

---

### Task 1: Testar as fontes na nuvem (bloqueante para publicar)

**Files:**
- Create: `tools/probe_quotes.py`, `.github/workflows/probe-quotes.yml` (temporários)
- Create: `docs/fonte-cotacoes.md`

**Interfaces:**
- Produces: resultado de acesso ao Yahoo Finance e à CVM a partir do GitHub, e atraso medido da cotação.

- [ ] **Step 1:** Criar a branch `movimentacao-diretoria`, e nela commitar a spec e este plano.
- [ ] **Step 2:** Escrever `probe_quotes.py`: para `PETR4` e `VALE3` (exemplos genéricos), consultar `https://query1.finance.yahoo.com/v8/finance/chart/<TICKER>.SA?range=1mo&interval=1d&events=div,splits` com `User-Agent: Mozilla/5.0`; baixar `https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/VLMO/DADOS/vlmo_cia_aberta_<ANO>.zip` para 2025 e 2026. Imprimir status HTTP, idade em minutos de `meta.regularMarketTime` e se o ZIP abre. Sair com código 1 se algo falhar.
- [ ] **Step 3:** Rodar no PC: `.venv/Scripts/python tools/probe_quotes.py`. Esperado: tudo 200 e código 0.
- [ ] **Step 4:** Criar o workflow com `on: push: branches: [movimentacao-diretoria]`, porque `workflow_dispatch` só funciona a partir da `main`. **Pedir autorização ao usuário** e fazer push da branch. Esperado: execução verde.
- [ ] **Step 5:** Se o acesso for bloqueado, **parar** e levar alternativas com preço intradiário ao usuário. Se funcionar, seguir para a Task 2.
- [ ] **Step 6:** Com o mercado aberto (primeiro pregão possível: segunda, 28/12/2026), usar **Re-run jobs** 3 vezes, em horários diferentes, e anotar a idade da cotação. Pode ocorrer em paralelo às Tasks 2–5, mas bloqueia a Task 6. Se passar de 30 minutos, consultar o usuário.
- [ ] **Step 7:** Registrar URLs, campos, atraso e data dos testes em `docs/fonte-cotacoes.md`. Remover os dois arquivos temporários. Commit: `docs: fonte de cotações testada a partir do GitHub`.

### Task 2: Cotações e regra de queda

**Files:**
- Create: `monitor_ri/quotes.py`, `tests/test_quotes.py`, `tests/fixtures/yahoo_PETR4.json` (resposta real)
- Modify: `monitor_ri/config.py`, `tests/test_config.py`

**Interfaces:**
- Produces:
  - `Config.drop_day_pct: float = 4.0`, `Config.drop_2d_pct: float = 5.0` (no fim da dataclass, com padrão)
  - `class QuoteError(Exception)`, `class QuoteNotFound(QuoteError)`
  - `@dataclass(frozen=True) Quote(ticker: str, price: float, low: float, at: datetime, prev_close: float, prev2_close: float, dividends: tuple[tuple[date, float], ...] = (), splits: tuple[date, ...] = ())`
  - `@dataclass(frozen=True) Drop(quote: Quote, price: float, day_pct: float, two_day_pct: float, final: bool)`; percentuais negativos, ex. `-4.2`
  - `YahooClient(session: requests.Session | None = None, timeout: float = 15).get_quote(ticker: str) -> Quote`
  - `find_drop(q: Quote, day_pct: float, two_day_pct: float, final: bool = False) -> Drop | None`

- [ ] **Step 1: Testes que falham**

```python
def q(price=100.0, low=None, prev=100.0, prev2=100.0):
    return Quote("ABCD3", price, low or price, datetime(2026, 12, 22, 11, 20, tzinfo=TZ), prev, prev2)

@pytest.mark.parametrize("quote,avisa", [
    (q(price=96.0), True),                 # exatamente -4% no dia
    (q(price=96.01), False),
    (q(price=95.0, prev=97.0), True),      # -2,1% no dia, exatamente -5% em 2 pregões
    (q(price=95.1, prev=97.0), False),
    (q(price=110.0), False),               # alta nunca avisa
])
def test_limites(quote, avisa):
    assert (find_drop(quote, 4.0, 5.0) is not None) is avisa

def test_final_usa_a_minima():
    recuperou = q(price=99.0, low=95.0)
    assert find_drop(recuperou, 4.0, 5.0) is None
    d = find_drop(recuperou, 4.0, 5.0, final=True)
    assert d.price == 95.0 and round(d.day_pct, 1) == -5.0 and d.final
```

  Com `responses`, em `get_quote`:
  - `test_fechamentos_ignoram_o_pregao_de_hoje`: com e sem a barra de hoje, `prev_close` e `prev2_close` são os dois últimos fechamentos de datas anteriores à de `at`.
  - `test_barras_nulas_sao_ignoradas`: `close: null` no meio da série não vira fechamento.
  - `test_eventos_so_da_janela`: provento e desdobramento entram só se `data do prev2 < data <= data de at`.
  - `test_404_e_ticker_inexistente` → `QuoteNotFound`; `test_500_timeout_e_json_invalido` → `QuoteError`, com mensagem sem ticker nem URL.
  - Em `test_config.py`: ausente ou `""` → 4.0 e 5.0; `"3,5"` e `"3.5"` → 3.5; `"abc"`, `"0"` e `"-4"` → `ConfigError`.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_quotes.py tests/test_config.py -q` → FAIL (módulo inexistente).
- [ ] **Step 3:** Implementar. `price`, `low` e `at` vêm de `meta.regularMarketPrice`, `regularMarketDayLow` e `regularMarketTime`; fechamentos, de `indicators.quote[0].close`. Comparar com tolerância de `1e-9`. Menos de 2 fechamentos anteriores → `QuoteError`.
- [ ] **Step 4:** Repetir o comando → PASS.
- [ ] **Step 5:** Commit: `feat: cotações e regra de queda`.

### Task 3: Negociações da CVM (VLMO)

**Files:**
- Create: `monitor_ri/movements.py`, `tests/test_movements.py`
- Modify: `docs/fonte-cvm.md` (seção VLMO)

**Interfaces:**
- Consumes: `SourceError` de `cvm.py`; `Company.cvm_code` (só dígitos, sem zeros à esquerda).
- Produces:
  - `GROUPS = ("Controladores", "Conselho", "Diretoria")`
  - `@dataclass(frozen=True) Totals(bought: int = 0, bought_value: float = 0.0, sold: int = 0, sold_value: float = 0.0)`
  - `@dataclass(frozen=True) Movements(first_month: str, last_month: str, totals: dict[str, Totals], last_trade_month: str | None, other_in: int, other_out: int, form_url: str)`; meses em `"AAAA-MM"`; `totals` sempre tem os 3 grupos
  - `VlmoClient(session=None, timeout: float = 30).load(today: date) -> VlmoData`; baixa os arquivos do ano corrente e do anterior
  - `VlmoData.movements(cvm_code: str, months: int = 12) -> Movements | None`; `None` se a empresa não tiver formulário

- [ ] **Step 1: Testes que falham.** Um helper `make_zip(year, forms, rows)` gera ZIPs em memória, em latin-1 e separados por `;`, com os cabeçalhos reais. Casos:
  - `test_soma_por_grupo`: duas vendas de controlador (100 a R$ 10 e 50 a R$ 12) → `sold == 150`, `sold_value == 1600.0`; os outros grupos ficam zerados.
  - `test_usa_so_a_versao_mais_recente`: versões 1 e 2 do mesmo mês, cada uma com venda de 100 → `sold == 100`.
  - `test_versao_nova_sem_linhas_usa_a_anterior`.
  - `test_ignora_o_que_nao_e_acao_da_companhia`: linhas com `Tipo_Empresa` `Controladora`/`Controlada`, ou ativo `Debêntures`/`Opção de Compra`, não entram; `Ações` e `Units` entram.
  - `test_outras_entradas_e_saidas_separadas`: `Outras Saídas` de 500 → `other_out == 500` e `sold == 0`; `Saldo Inicial` não conta em nada.
  - `test_janela_de_12_meses_cruza_o_ano`: último formulário em `2026-11` → `first_month == "2025-12"`; venda em `2025-11` fica fora.
  - `test_codigo_cvm_com_zeros`: `"009512"` no arquivo casa com `"9512"`.
  - `test_ano_corrente_ainda_sem_arquivo`: em janeiro, 404 no ano corrente usa só o anterior; 404 nos dois → `SourceError`.
  - `test_zip_corrompido` → `SourceError`, com mensagem sem URL.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_movements.py -q` → FAIL.
- [ ] **Step 3:** Implementar com estas regras:
  - `vlmo_cia_aberta_<ANO>.csv` liga `Codigo_CVM` a `CNPJ_Companhia` e traz `Link_Download`; `vlmo_cia_aberta_con_<ANO>.csv` traz as movimentações. O elo é CNPJ + `Data_Referencia` + `Versao`.
  - Por mês, usar a maior versão que tenha linhas no arquivo `con`.
  - Grupos por `Tipo_Cargo`: `Controlador ou Vinculado`, `Conselho de Administração ou Vinculado`, `Diretor ou Vinculado`. Os demais cargos ficam fora.
  - Mercado: `Compra à vista` e `Venda à vista`. `other_in`/`other_out`: os demais tipos, exceto `Saldo Inicial` e empréstimos (`empréstimo` no nome), conforme `Tipo_Operacao` `Crédito`/`Débito`.
- [ ] **Step 4:** Repetir → PASS. Conferir uma empresa com os dados reais, comparando com uma soma independente. Não commitar qual.
- [ ] **Step 5:** Documentar a fonte. Commit: `feat: negociações de controladores e diretoria`.

### Task 4: Textos das mensagens

**Files:**
- Create: `monitor_ri/alert_messages.py`, `tests/test_alert_messages.py`

**Interfaces:**
- Consumes: `Drop`, `Movements`, `MAX_LEN`.
- Produces:
  - `format_drop(drop: Drop, mov: Movements | None) -> str`
  - `format_monthly(month: str, items: list[tuple[str, Movements]], complement: bool) -> list[str]`; cada `Movements` cobre só 1 mês, e `str` é o rótulo da empresa
  - `format_quote_not_found(tickers: list[str]) -> str`, `format_alerts_failure() -> str`

- [ ] **Step 1: Testes que falham.** O caso principal compara o texto inteiro:

```
📉 ABCD3 · -4,2% hoje · -5,6% em 2 pregões
R$ 10,00 às 11:20

Negociações no mercado, dez/25 a nov/26:
• Controladores: venderam 1.000.000 (R$ 10,0 mi), compraram 50.000 (R$ 500 mil)
• Conselho: sem negociações
• Diretoria: venderam 5.000 (R$ 50 mil)
Último mês com negociação: out/26

⚠️ Dados até nov/26; não incluem os meses seguintes.
📄 Formulário: https://exemplo/form
```

  Demais casos:
  - Final: a segunda linha vira `Mínima do dia: R$ 9,50 · último preço: R$ 9,90`.
  - `mov is None`: o bloco vira `Movimentações indisponíveis no momento.`, sem a linha de link.
  - Outras movimentações: `Outras entradas: 500 · outras saídas: 0 (transferências, planos etc.)`, só se alguma for diferente de zero.
  - Provento: `ℹ️ Provento descontado em 22/12: R$ 1,19 por ação; parte da queda pode vir disso.`
  - Desdobramento: `⚠️ Houve desdobramento ou grupamento em 22/12; a variação pode estar distorcida.`
  - Valores: `R$ 850`, `R$ 50 mil`, `R$ 4,2 mi`, `R$ 1,3 bi`.
  - Mensal: título `📊 Negociações de nov/26` (com ` · complemento` quando for o caso); empresas sem compra nem venda em `Sem negociações: X, Y`. Com 40 empresas, gera várias mensagens de até 1500 caracteres, sem partir o bloco de uma empresa nem perder nenhuma.
  - Falhas: `⚠️ Monitor RI: não encontrei cotação para XPTO3. Esses tickers ficam sem aviso de queda.` e `⚠️ Monitor RI: hoje não consegui concluir a checagem de quedas ou das negociações. Tento de novo no próximo dia útil.`
- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_alert_messages.py -q` → FAIL.
- [ ] **Step 3:** Implementar, formatando números no padrão brasileiro sem depender do `locale` do sistema.
- [ ] **Step 4:** Repetir → PASS.
- [ ] **Step 5:** Commit: `feat: mensagens de queda e resumo mensal`.

### Task 5: Orquestração, estado e integração

**Files:**
- Create: `monitor_ri/alerts.py`, `tests/test_alerts.py`
- Modify: `monitor_ri/state.py`, `monitor_ri/__main__.py`, `tests/test_state.py`

**Interfaces:**
- Consumes: tudo das Tasks 2–4; `CvmClient.resolve_tickers`; `doc_key`; `Sender`/`SendError`.
- Produces:
  - `AlertState` em `state.py`: `alerted: list[str]`, `attempts: dict[str, int]`, `final_date: str | None`, `failure_date: str | None`, `warned_tickers: list[str]`, `monthly_seen: list[str]`, `monthly_reported: str | None`, `monthly_check_date: str | None`, `monthly_initialized: bool = False`
  - `load_state(path, cls=State)`; as chamadas atuais seguem iguais
  - `run_alerts(cfg, quotes, cvm, vlmo, sender, now: datetime, sleep=time.sleep, clock=time.monotonic) -> None`
  - `main(..., make_alert_deps: Callable | None = None)`, que devolve `(quotes, vlmo)`. Se `make_deps` for passado sem `make_alert_deps`, os alertas não rodam; assim os testes atuais não acessam a rede.

- [ ] **Step 1: Testes que falham**, com fakes no estilo de `test_run.py`. Datas: terça 22/12/2026 e quarta 23/12/2026.
  - Queda às 11:20 → 1 mensagem; às 11:30, ainda em queda → nenhuma; no dia seguinte, nova queda → outra.
  - `PETR3` e `PETR4` em queda → 1 mensagem, da primeira na ordem da lista.
  - Sábado, 09:50, ou cotação com data de ontem → nenhuma mensagem, inclusive às 22:10.
  - Queda que se recuperou entre execuções → aviso às 18:30 com `final`; às 18:40 → nada.
  - Envio falha às 11:20, preço se recupera às 11:30 → aviso às 18:30.
  - 3 falhas de envio do mesmo aviso → para de tentar no dia (`MAX_SEND_ATTEMPTS = 3`).
  - Sem quedas → `vlmo.load` e `resolve_tickers` não são chamados pela checagem de quedas. Com 3 quedas → `vlmo.load` chamado 1 vez.
  - `SourceError` em `load` ou `resolve_tickers` → aviso sai com `Movimentações indisponíveis`.
  - `QuoteError` em um ticker → os outros são avisados; persistindo às 22:10 → `format_alerts_failure()` uma vez no dia.
  - `QuoteNotFound` → aviso único entre dias, sem contar como falha diária.
  - Mensal: a primeira execução só registra os meses existentes; mês novo → 1 resumo; empresa que entrega depois → `complemento` só com ela; reapresentação → nada; falha da CVM → tenta na execução seguinte.
  - Orçamento de 120 s estourado → para sem marcar o que não foi feito.
  - O arquivo de estado não contém ticker em claro.
  - Em `main`: `run_alerts` levanta exceção inesperada → `run_once` ainda envia o comunicado, retorno 1, e a saída traz só o tipo do erro. Execução normal → saída continua `execução concluída`.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_alerts.py tests/test_state.py -q` → FAIL.
- [ ] **Step 3:** Implementar:
  - Estado em `cfg.state_path.with_name("alerts.json")`, salvo após cada envio.
  - Chave do aviso: `doc_key(f"{data}:{ticker[:4]}", salt)`; chave mensal: `doc_key(f"{mes}:{cvm_code}", salt)`. Só o último mês divulgado de cada empresa entra no resumo.
  - Checagem mensal uma vez por dia, a partir das 09:00, em qualquer dia da semana, depois da checagem de quedas.
  - `monthly_reported` guarda o último mês resumido; o mesmo mês outra vez é complemento.
  - `final_date` só é marcado quando todas as cotações foram obtidas e nenhum envio está pendente. Reter até 500 chaves em `alerted` e 5000 em `monthly_seen`.
  - Pausa de `SEND_PAUSE_S` entre mensagens.
- [ ] **Step 4:** `.venv/Scripts/python -m pytest -q` → tudo passa, incluindo os 68 testes anteriores sem alteração.
- [ ] **Step 5:** Commit: `feat: aviso de queda e resumo mensal integrados`.

### Task 6: Publicação e guia

**Files:**
- Modify: `.github/workflows/monitor.yml`, `docs/GUIA-INSTALACAO.md`

- [ ] **Step 1:** Em `monitor.yml`, passar `DROP_DAY_PCT` e `DROP_2D_PCT` a partir de `secrets`. O cache já salva a pasta `state` inteira.
- [ ] **Step 2:** Acrescentar ao guia: o que chega e quando, como mudar os limites, por que os dados são mensais, e que uma ação pode se recuperar depois do aviso.
- [ ] **Step 3:** Ensaio no PC: rodar `run_alerts` com cotações e CVM reais, tickers genéricos, limites de 0,01% e um `Sender` que só imprime. Conferir um aviso com o formulário original da CVM. Fora do horário de pregão, passar `now` igual ao horário da última cotação.
- [ ] **Step 4:** Rodar todos os testes. Commit: `docs: guia do aviso de queda`.
- [ ] **Step 5:** Com a medição da Task 1 aprovada, **pedir autorização ao usuário** para merge na `main` e push. Isso coloca o recurso no ar.
- [ ] **Step 6:** Conferir com o usuário, no primeiro pregão: execuções verdes no GitHub, comunicados chegando normalmente e o primeiro aviso de queda com horário coerente.
