# Radar de proventos — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Avisar no WhatsApp todo provento novo de 2% ou mais, de qualquer empresa líquida da bolsa, enquanto ainda dá para comprar, e avisar de novo no alvo ou na data com.

**Architecture:** Novos módulos no pacote `monitor_ri`: leitura do relatório (`proventos.py`), textos (`radar_messages.py`) e orquestração (`radar.py`). `cvm.py` e `quotes.py` ganham métodos novos, sem mudar os atuais. O radar roda por último em `__main__`, isolado por `try` e com estado próprio (`radar.json`).

**Tech Stack:** Python ≥3.12, `requests`, `pypdf` (nova), `anthropic` (já usada), `pytest`, `responses`.

**Spec:** `docs/superpowers/specs/2026-12-25-radar-proventos-design.md`

## Global Constraints

- Mínimos: provento de **2%** (`RADAR_MIN_PCT`) e giro mediano de **R$ 5 milhões/dia** em 60 pregões (`RADAR_MIN_VOLUME`). Vazio = padrão.
- Percentual = valor bruto ÷ último fechamento antes do dia do anúncio.
- Alta anterior = preço atual ÷ fechamento do **3º pregão antes do dia do anúncio**.
- Alvo = preço do primeiro aviso × (1 + percentual).
- Fuso `America/Sao_Paulo`. Ainda dá para comprar se `data com > hoje`, ou se `data com == hoje` e forem menos de 16:30.
- Valores e datas vêm só da leitura por código. A IA decide apenas o tipo (dividendo ou JCP) e nunca altera números.
- Sem recomendação de compra ou venda. Mensagens com até `MAX_LEN = 1500`, sem cortar o link.
- Logs silenciosos: só tipos de erro. Lista do usuário nunca aparece em código, testes, documentos ou estado.
- Orçamento de 90 s por execução; downloads um por vez.
- O radar nunca impede comunicados e avisos de queda, que rodam antes.
- `git push`, merge e mudanças no GitHub só com autorização do usuário.

## Review Focus

1. **Dividendo e JCP em relatórios separados, com minutos de diferença:** são somados; se cada um tem 1,2%, o segundo dispara o aviso. Teste na Task 4.
2. **Provento parcelado:** usa o valor total e mostra a primeira parcela, sem contar em dobro. Teste na Task 1.
3. **Relatório reapresentado sem mudança relevante:** nenhuma mensagem. Teste na Task 4.
4. **Anúncio à noite, na véspera de fim de semana ou feriado:** o aviso sai com o último fechamento, identificado como tal. Testes nas Tasks 3 e 4.
5. **CVM devolve página HTML em vez de PDF:** nova tentativa, sem perder o provento. Testes nas Tasks 1 e 4.

---

### Task 1: Listar e ler os relatórios

**Files:**
- Create: `monitor_ri/proventos.py`, `tests/test_proventos.py`
- Create: `tests/fixtures/proventos/` com PDFs reais de `B3SA` (parcelado), `BMEB` (duas classes), uma unit (`CDAM`) e `PATI` (fora do modelo, protocolo 1559266)
- Modify: `monitor_ri/cvm.py`, `tests/test_cvm.py`, `pyproject.toml` (`pypdf>=5`), `docs/fonte-cvm.md`

**Interfaces:**
- Produces:
  - `RawDocument(doc_id: str, cvm_code: str, company_name: str, doc_type: str, title: str, published_at: datetime, url: str, pdf_url: str)` em `models.py`
  - `CvmClient.list_all(doc_types: list[str] | None, since: datetime, until: datetime) -> list[RawDocument]`; `None` = todos os tipos; só `Ativo`. `list_documents` passa a compartilhar a requisição, com o mesmo comportamento. `download_pdf` aceita os dois tipos de documento
  - `ReportError(Exception)`
  - `Item(ticker: str, value: float, payment: date | None, installments: bool)`
  - `Report(provento_id: str, version: int, announced: date, last_day: date, items: tuple[Item, ...])`
  - `parse_report(pdf: bytes, delivered: datetime) -> Report`

- [ ] **Step 1: Testes que falham**
  - `test_duas_classes`: `BMEB3` com `1.3076` e `BMEB4` com `1.438359`; `last_day == date(2026, 12, 22)`; pagamento em `13/01/2027`.
  - `test_parcelado`: `B3SA3` com itens `0.29653830` (`installments=True`, `payment=date(2026, 1, 12)`, a primeira parcela) e `0.08214111` (à vista); as parcelas não viram itens.
  - `test_unit`: `CDAM` → sufixo `11`.
  - `test_fora_do_modelo`, `test_bytes_que_nao_sao_pdf` e `test_sem_acao_reconhecida` → `ReportError`, com mensagem sem nome nem URL.
  - `test_anuncio`: versão 1 usa a data de entrega; versão maior usa a data ao lado do protocolo `IPE`.
  - `test_ticker_do_isin`: `ACNOR→3`, `ACNPR→4`, `ACNPA→5`, `ACNPB→6`, `ACNPC→7`, `CDAM→11`; BDR, debênture e recibo são ignorados.
  - Em `test_cvm.py`: `list_all` traz empresas fora da lista, filtra por tipo, exclui `Inativo` e `Cancelado`; os testes atuais seguem intactos.
- [ ] **Step 2:** `.venv/Scripts/python -m pip install -e ".[dev]"` e `.venv/Scripts/python -m pytest tests/test_proventos.py tests/test_cvm.py -q` → FAIL.
- [ ] **Step 3:** Implementar. O texto quebra o ISIN e a última casa decimal em linhas separadas (`BRB3SAACN\nOR6`, `0,2965383000\n0`); juntar antes de ler. Os itens ficam entre o cabeçalho que termina em `Pagamento` e a linha `Parcelamento`. Valor: vírgula decimal nos itens, ponto nas parcelas. A soma das parcelas deve bater com o item parcelado (tolerância de 1%), senão `ReportError`.
- [ ] **Step 4:** Repetir → PASS. Conferir com os 734 textos já baixados na simulação: pelo menos 730 lidos.
- [ ] **Step 5:** Documentar a categoria em `docs/fonte-cvm.md`. Commit: `feat: leitura do Relatório Proventos`.

### Task 2: Histórico de preços e avaliação

**Files:**
- Modify: `monitor_ri/quotes.py`, `monitor_ri/config.py`, `monitor_ri/proventos.py` e os testes correspondentes

**Interfaces:**
- Consumes: `Item`, `Report`.
- Produces:
  - `History(ticker: str, price: float, at: datetime, bars: tuple[tuple[date, float, int], ...], splits: tuple[date, ...])`; `bars` = data, fechamento, volume
  - `YahooClient.get_history(ticker: str) -> History` (`range=6mo`)
  - `Config.radar_min_pct: float = 2.0`, `Config.radar_min_volume: float = 5_000_000.0`
  - `Opportunity(ticker, value, pct, price, at, target, prior_rise_pct, turnover, split)`
  - `evaluate(ticker: str, value: float, announced: date, h: History) -> Opportunity`; não aplica os mínimos
  - `can_still_buy(last_day: date, now: datetime) -> bool`

- [ ] **Step 1: Testes que falham**
  - `test_percentual_usa_fechamento_antes_do_anuncio`: fechamentos 9, 9.5, 9.8, 10 antes do anúncio, valor 0.38, preço 10.2 → `pct == 3.8`, `target == 10.5876`.
  - `test_alta_desde_3_pregoes_antes`: no mesmo caso, base 9.5 → `prior_rise_pct ≈ 7.37`; o pregão do dia do anúncio não entra na base.
  - `test_giro_e_mediana_de_60_pregoes`: um dia de volume atípico não muda o resultado.
  - `test_menos_de_20_pregoes` → `QuoteError`.
  - `test_desdobramento_na_janela` → `split is True`.
  - `test_ainda_da_para_comprar`: hoje às 16:29 sim, às 16:30 não; amanhã sim; ontem não.
  - Config: `"2,5"` → 2.5; `"5000000"` aceito; negativo ou texto → `ConfigError`.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_proventos.py tests/test_quotes.py tests/test_config.py -q` → FAIL.
- [ ] **Step 3:** Implementar, reaproveitando a requisição e os erros de `get_quote`. Barras com fechamento nulo são ignoradas, exceto se for uma das 3 últimas antes do anúncio (→ `QuoteError`).
- [ ] **Step 4:** Repetir → PASS.
- [ ] **Step 5:** Commit: `feat: avaliação de proventos`.

### Task 3: Tipo do provento e mensagens

**Files:**
- Create: `monitor_ri/radar_messages.py`, `tests/test_radar_messages.py`
- Modify: `monitor_ri/summarize.py`, `tests/test_summarize.py`

**Interfaces:**
- Consumes: `Opportunity`, `Item`, `RawDocument`.
- Produces:
  - `kind_from_titles(titles: list[str]) -> str | None` em `proventos.py`: `"dividendo"` ou `"JCP"` só se um único tipo aparecer; `None` se houver os dois ou nenhum
  - `Summarizer.classify_provento(pdf: bytes, value: float) -> str | None`: `"dividendo"`, `"JCP"`, `"dividendo e JCP"` ou `None`; qualquer outra resposta ou erro → `None`
  - `format_opportunity(ops: list[Opportunity], kind: str | None, last_day: date, payment: date | None, installments: bool, url: str, now: datetime) -> str`
  - `format_target(ticker: str, rise_pct: float) -> str`, `format_last_day(ticker: str, rise_pct: float) -> str`
  - `format_update(ticker: str, changes: list[tuple[str, str, str]], url: str) -> str` (campo, antes, depois)
  - `format_unreadable(company: str, url: str) -> str`

- [ ] **Step 1: Testes que falham**, com o texto exato:

```
💰 ABCD3 · provento de R$ 0,50 (3,8%)
Tipo: JCP · valor bruto, antes do imposto
Comprar até: 28/12 · Pagamento: 12/01

Preço: R$ 13,20 às 11:20
Desde 3 pregões antes do anúncio: +2,1% (55% do provento)
Alvo (+3,8%): R$ 13,70

📄 Relatório: https://exemplo/doc
```

  - Tipo `None` → `Tipo não informado no relatório · valor bruto`.
  - Cotação que não é de hoje → `Preço: R$ 13,20 (fechamento de 23/12)`.
  - Alta anterior negativa → sem o trecho entre parênteses.
  - Parcelado → `Pagamento: parcelado, 1ª em 12/01`; sem data → `Pagamento: a definir`. Ano diferente do atual e mais de 12 meses à frente → `dd/mm/aaaa`.
  - Duas ações → um bloco de provento, preço e alvo para cada, com tipo, datas e link uma só vez.
  - `split` → a mesma linha de desdobramento do aviso de queda.
  - `🎯 ABCD3 atingiu o alvo: +3,9% desde o aviso`.
  - `⏰ ABCD3: hoje é a data com · +1,2% desde o aviso`, mais a linha `Quem vender hoje não recebe o provento. Amanhã a ação costuma abrir descontada.`
  - `✏️ ABCD3: provento corrigido`, com uma linha `Data com: 28/12 → 29/12` para cada mudança.
  - `⚠️ Radar: EMPRESA publicou um provento que não consegui ler. Confira:` e o link.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_radar_messages.py tests/test_summarize.py -q` → FAIL.
- [ ] **Step 3:** Implementar com os formatadores de `alert_messages.py`. A classificação usa o modelo já configurado e pede uma única palavra entre as opções.
- [ ] **Step 4:** Repetir → PASS.
- [ ] **Step 5:** Commit: `feat: mensagens do radar`.

### Task 4: Orquestração e estado

**Files:**
- Create: `monitor_ri/radar.py`, `tests/test_radar.py`
- Modify: `monitor_ri/state.py`, `monitor_ri/__main__.py`

**Interfaces:**
- Consumes: tudo acima; `doc_key`, `save_state`, `load_state`, `MAX_SEND_ATTEMPTS`, `SEND_PAUSE_S`.
- Produces:
  - `RadarState`: `initialized: bool`, `seen: list[str]`, `proventos: dict[str, dict]`, `groups: dict[str, dict]`, `attempts: dict[str, int]`, `unreadable: dict[str, int]`
  - `run_radar(cfg, cvm, quotes, summarizer, sender, now, sleep=time.sleep, clock=time.monotonic) -> None`
  - `main` chama o radar depois de `run_once`, só quando os alertas também rodam

**Decisão:** `radar.json` guarda os tickers dos proventos em andamento, porque o acompanhamento do alvo precisa deles. São ações da bolsa inteira, então não revelam a lista do usuário. O arquivo não é publicado.

- [ ] **Step 1: Testes que falham**, com fakes no estilo de `test_alerts.py`:
  - Primeira execução: registra os relatórios existentes, sem mensagem.
  - Relatório novo de 3,8% → 1 aviso; na execução seguinte → nada.
  - 1,9%, giro de R$ 4 milhões ou data com já passada → nada.
  - Dois relatórios da mesma empresa, data com e dia de anúncio, de 1,2% cada, em execuções diferentes → 1 aviso com 2,4%.
  - Um terceiro relatório depois do aviso → `✏️` com o novo valor, sem segundo 💰.
  - Versão 2 idêntica → nada; com data com alterada → `✏️`; versão 2 de provento não avisado que passa a 2% → 💰.
  - Duas classes que atendem → 1 mensagem; o acompanhamento segue a de maior giro.
  - Preço no alvo no dia seguinte → 1 `🎯` e nenhum `⏰` depois.
  - Alvo não atingido → 1 `⏰` na data com, a partir das 10:00, só com cotação do dia; aviso enviado na própria data com → sem `⏰`.
  - `SourceError` no download → tenta na execução seguinte; ainda falhando 48 h após a entrega → aviso de ilegível.
  - `ReportError` → aviso de ilegível na hora; no máximo 3 por dia.
  - `QuoteError` → tenta de novo até a data com. `QuoteNotFound` → ignora a ação.
  - Envio falha 3 vezes → para no dia e tenta no seguinte, se ainda der para comprar.
  - Tipo: título claro não chama a IA; ambíguo lê o anúncio; falha → `Tipo não informado`. Provento que não será avisado nunca chama a IA.
  - Orçamento de 90 s estourado → o restante fica para a execução seguinte.
  - Exceção inesperada → comunicados já enviados, saída só com o tipo do erro, retorno 1.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_radar.py -q` → FAIL.
- [ ] **Step 3:** Implementar:
  - Janela de busca: 72 h. Grupo = código CVM + data com + dia do anúncio.
  - Anúncio original: documentos da mesma empresa no dia do anúncio, exceto Relatório Proventos; ler com IA no máximo 2, dando preferência a Aviso aos Acionistas e Fato Relevante.
  - Estado salvo após cada envio. Remover proventos e grupos 60 dias após a data com; reter 5000 vistos.
- [ ] **Step 4:** `.venv/Scripts/python -m pytest -q` → tudo passa, com os 165 testes anteriores sem alteração.
- [ ] **Step 5:** Commit: `feat: radar de proventos integrado`.

### Task 5: Ensaio, guia e publicação

**Files:**
- Modify: `.github/workflows/monitor.yml` (`RADAR_MIN_PCT`, `RADAR_MIN_VOLUME`), `docs/GUIA-INSTALACAO.md`

- [ ] **Step 1:** Ensaio no PC com os relatórios de 14 a 24/12/2026 e um `Sender` que só imprime. Conferir 3 avisos contra o PDF original e a contagem contra a simulação.
- [ ] **Step 2:** Guia: o que chega, como mudar os mínimos, resultado da simulação com seus limites, e o desconto após a data com.
- [ ] **Step 3:** Rodar todos os testes. Commit: `docs: guia do radar de proventos`.
- [ ] **Step 4:** Revisão independente do ramo inteiro e correção do que for importante.
- [ ] **Step 5: Pedir autorização ao usuário** para publicar. O aviso de queda vai ao ar antes; o radar entra depois de um pregão completo sem erros.
- [ ] **Step 6:** No primeiro dia útil, conferir as execuções no GitHub e a duração, que deve ficar bem abaixo de 12 minutos.
