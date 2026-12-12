# Monitor de comunicados de RI → WhatsApp — Design

Data: 2026-12-11

## Intenção e o porquê

O usuário investe em ações da B3 e quer **ler, pelo WhatsApp, o que as empresas que ele acompanha comunicam ao mercado** (fatos relevantes, comunicados, avisos), para decidir rapidamente se compra ou vende. Hoje isso exige entrar manualmente nos sites de RI de cada empresa.

Sucesso = poucos minutos depois de uma empresa da lista publicar um documento, chega no WhatsApp dele uma mensagem com o tipo do documento, o título, um resumo curto e o link para o original — inclusive à noite e de madrugada, com o PC dele desligado.

## Objetivos

- Monitorar **só as empresas que o usuário escolher** (lista de tickers editável por ele).
- Checar novos documentos **a cada ~10 minutos**, 24h por dia.
- Para cada documento novo, enviar ao WhatsApp do usuário: **aviso + resumo por IA (3 a 5 linhas: o que aconteceu, valores, datas) + link do PDF original**.
- Nunca enviar o mesmo documento duas vezes; nunca perder um documento por falha temporária.

## Não-objetivos (v1)

- Monitorar todas as empresas da bolsa.
- Fundos (FIIs), ETFs e BDRs — só ações de companhias abertas (Empresas.NET). Se o usuário cadastrar um ticker que não seja de companhia aberta (ex.: terminado em 11 sem mapeamento para código CVM), o sistema deve avisá-lo no WhatsApp em vez de ignorar silenciosamente.
- Ler conteúdo que existe *apenas* nos sites de RI (apresentações, releases fora da CVM).
- Latência de segundos.
- Executar ordens de compra/venda ou recomendar operações.
- Interface gráfica / painel.

## Anti-objetivos (seria fracasso mesmo "funcionando")

- **Resumo que distorce o documento** (número errado, sentido invertido) sem o link do original para conferência. O link é obrigatório em toda mensagem, e o resumo deve se ater ao que está escrito.
- **Enxurrada de mensagens** (ex.: reenviar histórico antigo, duplicatas) — o usuário passaria a ignorar o canal.
- **Falha silenciosa**: o sistema para de funcionar e o usuário não percebe.
- Expor publicamente as empresas que o usuário acompanha.

## Restrições

- Usuário no Windows, não necessariamente técnico; editar a lista de empresas tem de ser simples.
- Custo próximo de zero: só os centavos da IA por documento.
- Toda companhia aberta é obrigada a protocolar fatos relevantes e comunicados na **CVM (Empresas.NET / RAD)**, que a B3 replica — essa é a fonte, não os sites de RI individuais.
- GitHub Actions: cron mínimo de 5 min e execuções agendadas podem atrasar alguns minutos (aceito pelo usuário). Repositórios **privados** têm 2.000 min/mês grátis — insuficiente para ~4.300 execuções/mês; repositórios **públicos** têm minutos ilimitados.

## Abordagens consideradas

1. **Script no PC do usuário (Agendador do Windows) + CallMeBot** — custo zero, simples; mas não roda com o PC desligado, justamente quando muitos fatos relevantes saem (noite / pré-abertura). Descartada.
2. **Nuvem + API oficial do WhatsApp (Meta)** — mais confiável, 24h; exige conta Meta Business, modelo de mensagem aprovado (1–3 dias) e custo por mensagem. Adiada.
3. **Escolhida: nuvem (GitHub Actions) + CallMeBot agora, com o envio isolado num módulo trocável** para migrar à API da Meta depois sem reescrever o resto. Roda 24h de graça e começa a funcionar hoje.
4. Descartadas cedo: no-code (n8n/Make — caro e frágil com PDFs) e Telegram (mais fácil, mas o usuário quer WhatsApp).

## Decidido pelo usuário

- Acompanhar apenas uma lista de empresas escolhida por ele.
- Frequência de ~10 minutos.
- Formato da mensagem: aviso + resumo por IA + link.
- Abordagem 3 acima.
- Apenas ações de companhias abertas por enquanto (sem FIIs, ETFs, BDRs).
- **Se a fonte da CVM/B3 bloquear os servidores do GitHub** (fora do Brasil): migrar a execução para um servidor pequeno no Brasil (~R$20–40/mês), mantendo os ~10 minutos. Só contratar se o bloqueio for confirmado; cair para os dados abertos diários **não** é aceitável. Por isso o código deve rodar igual no GitHub Actions e num servidor comum (cron), com o estado num formato que funcione nos dois. A primeira tarefa do plano é testar o acesso à fonte a partir do GitHub Actions.

## Design

Fluxo de cada execução (a cada 10 min, via GitHub Actions):

1. **Ler configuração**: lista de tickers e tipos de documento.
2. **Buscar documentos recentes na CVM** para essas empresas (janela das últimas ~24h, para cobrir atrasos e falhas anteriores).
3. **Filtrar os já processados** usando o arquivo de estado.
4. Para cada documento novo:
   a. baixar o PDF;
   b. gerar o resumo com a API do Claude (modelo `claude-haiku-5-5`, barato e rápido), com instrução de se ater ao texto, citar valores e datas exatamente como aparecem e responder em português;
   c. montar a mensagem e enviar pelo módulo de WhatsApp;
   d. só então marcar como processado.
5. **Salvar o estado** (commit no próprio repositório).

Formato da mensagem:

```
📢 PETR4 · Fato Relevante
Aprovação de distribuição de dividendos
11/12/2026 19:42

• <resumo, 3 a 5 linhas>

📄 Documento original: <link CVM>
```

Regras de robustez:

- **Primeira execução** marca tudo que já existe como visto, sem enviar (evita enxurrada).
- Se o **resumo falhar** (PDF escaneado ilegível, erro da IA), envia mesmo assim com título + link e a nota "resumo indisponível".
- Se o **envio falhar**, não marca como processado; tenta de novo na próxima execução.
- **Alerta de saúde**: se a busca na CVM falhar por várias execuções seguidas (ex.: 6 = ~1h), envia uma mensagem avisando que o monitor está com problema; e uma vez por dia, uma mensagem curta "monitor ativo, N documentos enviados" (ver canal de alerta independente abaixo).
- Mensagens longas são truncadas no limite do CallMeBot, preservando sempre o link.

## Chamadas que fiz (o usuário pode corrigir)

- **Repositório público, com a lista de tickers guardada em segredo do GitHub** (não em arquivo do repo): minutos ilimitados de graça. Nível de proteção: impedir que um curioso veja a carteira, sem blindagem contra quem investigue a fundo. Para isso: logs do Actions não mostram tickers, títulos nem IDs; o estado guarda hashes **com sal secreto**; e o estado **não é commitado** (commits com horário permitiriam cruzar com os protocolos da CVM). Ele fica no cache do GitHub Actions (chave nova a cada execução, restaurada por prefixo). Se o cache se perder, vale a mesma regra da primeira execução: marcar tudo como visto sem enviar e avisar o usuário. Sem commits, o GitHub desativa agendamentos após 60 dias sem atividade, então é preciso um mecanismo de keep-alive (escolha de quem construir). Chaves (Claude, CallMeBot, sal) ficam em GitHub Secrets.
- **Canal de alerta independente do WhatsApp**: notificações de falha do GitHub Actions por e-mail (ativadas por padrão; o guia confirma isso) e um check-in a cada execução num serviço gratuito de monitoramento (ex.: healthchecks.io), que manda e-mail se não houver check-in por cerca de 1h. O "monitor ativo" no WhatsApp passa a ser **diário** (uma linha, de manhã antes da abertura), no lugar do semanal.
- Tipos monitorados por padrão: **Fato Relevante, Comunicado ao Mercado e Aviso aos Acionistas**; configurável.
- Linguagem: **Python**.
- Editar a lista = editar a variável `TICKERS` nas configurações do repositório no GitHub (ex.: `PETR4,VALE3,ITUB4`). O design deve ter um passo a passo com prints/texto para isso.
- Mensagens fora do horário (madrugada) são enviadas normalmente — o celular do usuário controla o som.

## Deixado para quem for construir

- **Endpoint exato da CVM**: não há API JSON oficial documentada. Verificar contra requisições reais qual é a melhor fonte quase em tempo real — a consulta do RAD/Empresas.NET usada pelo site da CVM, o Plantão de Notícias da B3, ou os dados abertos de IPE (`dados.cvm.gov.br`, provavelmente atualização diária — lento demais como fonte principal). Mapear ticker → código CVM da empresa.
- Mandar o PDF direto para o Claude ou extrair texto antes; limite de páginas para documentos longos.
- Estrutura de código, testes, formato exato do arquivo de estado.
- Guia de instalação passo a passo para o usuário: criar conta no GitHub, criar o repo, cadastrar no CallMeBot (enviar a mensagem de ativação para o bot e obter a apikey), obter a chave da API do Claude, configurar os Secrets.
