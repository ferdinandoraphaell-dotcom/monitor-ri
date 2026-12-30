# Guia de instalação — Monitor de RI no WhatsApp

São cerca de 30 minutos, feitos uma única vez. Você vai criar 4 contas gratuitas (GitHub, CallMeBot, Anthropic e healthchecks.io) e copiar algumas chaves para o GitHub.

> **Importante:** as chaves e o seu número de telefone ficam **só** nos "Secrets" do GitHub, que ninguém mais consegue ver. Nunca os coloque em arquivos do projeto.

## 1. Ativar o CallMeBot (WhatsApp)

1. Abra https://www.callmebot.com/blog/free-api-whatsapp-messages/ e veja o **número atual do bot** (ele muda de tempos em tempos).
2. Salve esse número nos contatos do celular.
3. Mande para ele, pelo WhatsApp, a mensagem que a página indica (algo como `I allow callmebot to send me messages`).
4. Você recebe de volta uma **apikey** (um número). Anote.
5. Anote também o seu número no formato internacional, sem `+` nem espaços: `5511999999999`.

## 2. Chave da API da Anthropic (resumos por IA)

1. Crie uma conta em https://console.anthropic.com e adicione um crédito pequeno (cada resumo custa centavos).
2. Em **API Keys → Create Key**, copie a chave (começa com `sk-ant-`).

## 3. Monitoramento por e-mail (healthchecks.io)

Serve para você receber um e-mail se o monitor parar de funcionar.

1. Crie uma conta em https://healthchecks.io.
2. Crie um "check" com **Period = 10 minutes** e **Grace = 1 hour**.
3. Copie a **ping URL** (algo como `https://hc-ping.com/…`).

## 4. GitHub

1. Crie uma conta em https://github.com, se ainda não tiver.
2. Crie um repositório **público** chamado `monitor-ri` (botão **New**). Não marque nenhuma opção de README.
3. Me avise quando terminar: eu envio o código para lá.
4. No repositório, vá em **Settings → Secrets and variables → Actions → New repository secret** e crie um secret por linha:

| Nome | Valor |
|---|---|
| `TICKERS` | suas empresas, separadas por vírgula, ex.: `PETR4,VALE3,ITUB4` |
| `CALLMEBOT_PHONE` | seu número, ex.: `5511999999999` |
| `CALLMEBOT_APIKEY` | a apikey do passo 1 |
| `ANTHROPIC_API_KEY` | a chave do passo 2 |
| `STATE_SALT` | um texto aleatório longo, ex.: o resultado de `python -c "import secrets; print(secrets.token_hex(32))"` |
| `HEALTHCHECK_URL` | a ping URL do passo 3 |

Opcional: `DOC_TYPES` muda os tipos acompanhados. O padrão é `Fato Relevante,Comunicado ao Mercado,Aviso aos Acionistas`.

5. Confira se os e-mails de falha estão ativos: clique no seu avatar → **Settings → Notifications → Actions** e marque o envio de e-mail quando um workflow falhar.

## 5. Ligar o monitor

1. No repositório, abra a aba **Actions** e clique em **I understand my workflows, go ahead and enable them**, se essa mensagem aparecer.
2. Clique em **monitor → Run workflow**.
3. Em menos de 1 minuto deve chegar no seu WhatsApp: *"🔔 Monitor RI iniciado. Acompanhando N empresa(s)…"*.

A partir daí ele roda sozinho a cada ~10 minutos, mesmo com o seu PC desligado.

## 6. Garantir a execução a cada 10 minutos (cron-job.org)

O agendamento do próprio GitHub atrasa e às vezes pula execuções. O cron-job.org, gratuito, aciona o monitor na hora certa. O agendamento do GitHub continua como reserva.

### Criar a chave no GitHub

1. Foto do perfil → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. **Token name:** `acionador-monitor`. **Expiration:** 1 ano (anote a data para renovar).
3. **Repository access:** **Only select repositories** → `monitor-ri`.
4. **Permissions**, nas permissões de repositório: **Actions → Read and write**. Não marque mais nada além do que o GitHub incluir sozinho (*Metadata*, só leitura).
5. **Generate token** e copie a chave. Ela só aparece uma vez.

Essa chave permite acionar, cancelar e desativar as execuções desse repositório. Não permite mudar o código nem ler os secrets. Cole-a só no cron-job.org.

### Criar o acionador

1. Crie uma conta em https://cron-job.org e ative a verificação em duas etapas.
2. Crie um cronjob:
   - **URL:** `https://api.github.com/repos/ferdinandoraphaell-dotcom/monitor-ri/actions/workflows/monitor.yml/dispatches`
   - **Agendamento:** a cada 10 minutos
3. Nas opções avançadas:
   - **Método:** `POST`
   - **Corpo da requisição:** `{"ref":"main"}`
   - **Cabeçalhos:**

| Nome | Valor |
|---|---|
| `Authorization` | `Bearer ` seguido da chave (com um espaço entre os dois) |
| `Accept` | `application/vnd.github+json` |
| `X-GitHub-Api-Version` | `2026-03-10` |

4. Ative os avisos por e-mail de falha e de desativação do cronjob.
5. Faça uma execução de teste. O esperado é **200**. `401` indica chave errada ou vencida; `403` ou `404`, permissão ou repositório errado; `422`, corpo errado.

## Como mudar a lista de empresas

**Settings → Secrets and variables → Actions → `TICKERS` → Update**, e escreva a nova lista, por exemplo `PETR4,VALE3,ITUB4,WEGE3`. Vale a partir da próxima execução.

- Use os tickers da B3 (`PETR4`, `TAEE11` etc.).
- FIIs, ETFs e BDRs não são monitorados. Se você colocar um, recebe um aviso.

## O que você vai receber

- **Um comunicado novo:** empresa, tipo, título, horário, um resumo em tópicos e o link do documento original. Confira sempre o original antes de operar: o resumo é automático e pode errar algum detalhe.
- **Todo dia, de manhã (a partir das 8h):** `✅ Monitor RI ativo · N documento(s)…`. Se essa mensagem não chegar, algo está errado.
- **Se a CVM ficar fora do ar por ~1h:** um aviso, e outro quando ela voltar.
- **Se o monitor parar de rodar:** um e-mail do healthchecks.io.
- **Se uma ação cair 4% no dia ou 5% em 2 pregões:** um aviso com o que controladores, conselho e diretoria compraram e venderam nos últimos 12 meses divulgados. Sai no máximo um por dia para cada empresa.
- **Quando a CVM divulgar um novo mês:** um resumo das negociações das suas empresas. As que entregarem depois chegam num "complemento".

## Entendendo o aviso de queda

- **Horário:** o preço é checado a cada ~10 minutos, das 10h às 18h30, e a cotação gratuita pode ter atraso. Depois das 18h30, uma última checagem usa a mínima do dia.
- **A ação pode se recuperar:** o aviso sai na hora da queda. Na simulação com 7 ações, em quase metade dos casos a ação fechou acima do limite.
- **Provento já descontado:** quando a ação perde o direito a um dividendo ou JCP, o preço cai mesmo sem má notícia. O aviso tira esse valor (bruto) da conta e mostra também a variação sem o desconto. Se a fonte demorar a registrar o provento, o desconto não acontece.
- **Os dados são de meses anteriores:** as empresas informam as negociações à CVM só no mês seguinte. O aviso mostra até que mês os dados vão.
- **Venda não prova pessimismo:** pode ser imposto, partilha ou necessidade pessoal. A CVM informa o grupo, não o nome da pessoa.
- **Confira o formulário original antes de decidir:** em casos raros, o arquivo da CVM traz a mesma negociação repetida.

## Como mudar os limites de queda

Crie os secrets `DROP_DAY_PCT` (queda no dia) e `DROP_2D_PCT` (queda em 2 pregões) com o número em %, por exemplo `4` ou `3,5`. Sem eles, valem 4 e 5.

## Radar de proventos

O radar olha **todas as empresas da bolsa**, não só as da sua lista. Ele avisa quando sai um provento de pelo menos 2% do preço, de ação que negocia em média R$ 5 milhões ou mais por dia, enquanto ainda dá tempo de comprar.

- `💰` provento novo: valor, até quando comprar, data de pagamento, quanto a ação já subiu e o preço-alvo.
- `🎯` a ação atingiu o alvo: subiu, desde o aviso, o mesmo % do provento.
- `⏰` hoje é a data com e o alvo ainda não foi atingido. Sai sem o percentual se faltar cotação ou se a ação tiver sido desdobrada ou grupada.
- `✏️` a empresa corrigiu o valor ou alguma data de um provento já avisado. Se o valor mudou, vem o novo alvo.
- `⚠️` saiu um provento que o radar não conseguiu ler ou avaliar. Abra o link e confira.

Quando a empresa tem mais de uma ação no mesmo aviso, o `🎯` e o `⏰` acompanham só a mais negociada delas.

Para cada provento chega um `🎯` ou um `⏰`, nunca os dois. Se o `💰` sair na própria data com, o `⏰` é dispensado.

### Antes de usar para comprar e vender

- **O aviso sai com o relatório oficial da CVM, não com o anúncio da empresa.** O relatório costuma sair de 1 a 4 dias depois da aprovação do provento, e a ação pode já ter reagido. Por isso o aviso mostra a alta desde 3 pregões antes do relatório.
- **Depois da data com, a ação costuma abrir descontada** em um valor próximo ao do provento.
- **O valor é bruto.** Pode haver imposto na fonte.
- **O resultado passado foi pequeno.** Em 70 casos de 24/12/2025 a 24/12/2026, 74% deram ganho, com média de +1,34% por operação antes de custos e impostos. Descontando o Ibovespa, sobrou +0,65%; com 15% de imposto sobre o provento, +0,30%, diferença que pode ser só acaso. O pior caso perdeu 7,8%.

### Como mudar os mínimos

Crie os secrets `RADAR_MIN_PCT` (provento mínimo, em %) e `RADAR_MIN_VOLUME` (negociação média por dia, em reais, por exemplo `5000000`). Sem eles, ou com um valor inválido, valem 2 e 5000000.
