# Radar de proventos no WhatsApp — Design

Data: 2026-12-25 · Estado: aprovado em 2026-12-25 · Amplia o [Monitor de RI](2026-12-11-monitor-ri-whatsapp-design.md) e reaproveita as cotações do [aviso de queda](2026-12-24-movimentacao-diretoria-design.md)

## Intenção e o porquê

O usuário quer saber logo que uma empresa da bolsa anuncia um provento relevante, para avaliar a compra antes da data com e a venda depois. Hoje ele entra na B3, copia uma lista para o Excel e compara com a anterior, de segunda a sexta. O sistema passa a fazer isso e avisa no WhatsApp só o que é novo.

## Objetivos

- Avisar sobre todo provento novo de **2% ou mais** do preço da ação, enquanto ainda dá tempo de comprar.
- Cobrir **todas as empresas da bolsa**, não só as acompanhadas, com giro mediano de **R$ 5 milhões por dia** ou mais.
- Mostrar **quanto a ação já subiu desde o fechamento de 3 pregões antes do anúncio**.
- Avisar uma segunda vez quando a alta alcançar o % do provento ou, se isso não ocorrer, no dia da data com.

## Não-objetivos

- Recomendar compra ou venda, ou executar ordens.
- Saber se o usuário comprou, ou calcular o resultado dele.
- Cobrir FIIs, ETFs e BDRs.
- Atualizar a planilha do Excel ou a nota do Evernote.
- Montar a agenda completa de proventos e balanços. Fica para depois.

## Anti-objetivos

- Informar valor ou data com errados.
- Repetir avisos ou mandar os que já não permitem comprar.
- Sugerir que a estratégia tem ganho garantido.
- Atrasar ou prejudicar comunicados e avisos de queda.

## O que a simulação mostrou

732 relatórios da CVM, de 24/12/2025 a 24/12/2026. Compra no fechamento após o anúncio; venda no alvo ou, sem alvo, no fechamento do dia seguinte à data com.

| Medida, com provento de 2% ou mais | Resultado |
|---|---|
| Oportunidades | 70 no ano; de 1 a 2 por semana, com máximo de 13 |
| Ganho médio, sem imposto e custos | +1,34% |
| Acima do Ibovespa | +0,65% |
| Acima do Ibovespa, com 15% de imposto sobre o provento | +0,30%, sem significância estatística |
| Pior operação | -7,8% |

Alta desde 3 pregões antes do anúncio, até a compra:

| A ação já tinha subido | Casos | Ganho médio |
|---|---|---|
| Até 80% do provento | 39 | +0,74% |
| Mais de 80% do provento | 31 | +2,08% |

Ter subido antes **não** piorou o resultado. Por isso o aviso mostra o número sem chamar a compra de atrasada. A amostra é pequena e também não prova que comprar o que já subiu seja melhor.

## Fonte

Categoria **Relatório Proventos** da mesma consulta da CVM que o monitor já faz. É um PDF padronizado com código ISIN, valor bruto, último dia com direito, pagamento, número do provento e versão. Na simulação, 732 de 734 foram lidos por código, sem IA.

- O relatório **não informa se é dividendo ou JCP**. O sistema procura no anúncio original; se não tiver certeza, escreve "tipo não informado".
- O ISIN indica a ação: `BRABCDACNOR0` → `ABCD3`. Units e classes PN seguem a mesma lógica.

## Abordagens consideradas

1. **Escolhida: relatórios da CVM dentro do Monitor de RI.** Fonte oficial, sem login, e a infraestrutura já existe.
2. **Área logada da B3.** É a lista usada hoje, mas exigiria guardar a senha do usuário num serviço externo. Descartada.
3. **Sites agregadores.** O testado bloqueia robôs. Descartada.

## Design

### Aviso de provento novo

1. A cada execução, separar os Relatórios Proventos ainda não vistos, de todas as empresas.
2. Ler o PDF e somar os proventos da mesma ação com a mesma data com, anunciados no mesmo dia.
3. Calcular o percentual sobre o último fechamento antes do anúncio.
4. Enviar se atingir 2%, tiver o giro mínimo e ainda houver pregão para comprar até a data com, inclusive.
5. Se a empresa tiver mais de uma ação que atenda aos critérios, enviar uma só mensagem com todas.

Exemplo (valores ilustrativos):

```
💰 ABCD3 · provento de R$ 0,50 (3,8%)
Tipo: JCP · valor bruto, antes do imposto
Comprar até: 28/12 · Pagamento: 12/01

Preço: R$ 13,20 às 11:20
Desde 3 pregões antes do anúncio: +2,1% (55% do provento)
Alvo (+3,8%): R$ 13,70

📄 Relatório: <link CVM>
```

### Aviso de venda

O alvo é o preço do primeiro aviso mais o % do provento. Para cada provento avisado, sai **um** destes:

- `🎯 ABCD3 atingiu o alvo: +3,9% desde o aviso`, assim que ocorrer; ou
- `⏰ ABCD3: hoje é a data com · +1,2% desde o aviso`, na manhã da data com, lembrando que quem vender hoje não recebe o provento e que amanhã a ação costuma abrir descontada.

Se o primeiro aviso sair na própria data com, o lembrete é dispensado.

### Correções

Nova versão do mesmo provento só gera mensagem se mudar valor, data com ou pagamento, mostrando o antes e o depois.

### Falhas

- Relatório ilegível ou fora do modelo: avisar com nome da empresa e link, sem números, limitado a 3 por dia.
- Download que não vier como PDF: tentar de novo na próxima execução. Aconteceu na simulação com muitos pedidos seguidos, então os downloads são feitos um por vez.
- Sem cotação ou envio: tentar de novo até a data com.
- Uma falha aqui nunca impede comunicados e avisos de queda, que rodam antes.
- Primeira execução: marcar os relatórios existentes como vistos, sem enviar.

## Chamadas que fiz (o usuário pode corrigir)

- "3 pregões anteriores" = fechamento do terceiro pregão antes do dia do **relatório da CVM**, que é o "anúncio" usado na simulação e nos cálculos. Descoberto no ensaio: só 19% dos relatórios saem no dia da aprovação do provento; o normal é de 1 a 4 dias depois. A mensagem diz "antes do relatório".
- Lembrete da data com na manhã do próprio dia, a partir das 10h.
- Alvo contado a partir do preço do aviso, não dos 3 pregões anteriores.
- Avisos enviados também à noite, pois muitos anúncios saem depois do fechamento.
- Percentual e giro mínimos configuráveis sem mexer no código.

## Deixado para quem for construir

- Leitura de PDF por biblioteca (nova dependência, como `pypdf`).
- Localizar o anúncio original: a CVM não o liga ao relatório; buscar pela empresa e pelo dia. Quando o título não basta, a IA lê o anúncio só para dizer o tipo.
- Limite de tempo por execução, somado ao que já existe.
- Logs silenciosos. O estado guarda só tickers de proventos da bolsa inteira, que não revelam a lista do usuário.
- Testes com relatórios reais, incluindo parcelados, várias classes, units e um fora do modelo.
