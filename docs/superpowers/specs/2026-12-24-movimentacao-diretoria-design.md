# Movimentação de controladores e diretoria no WhatsApp — Design

Data: 2026-12-24 · Estado: aprovado em 2026-12-24 · Amplia o [Monitor de RI](2026-12-11-monitor-ri-whatsapp-design.md)

## Intenção e o porquê

O usuário quer, sempre que uma ação acompanhada cair muito, saber se controladores e diretoria compraram ou venderam. Hoje a tarefa é manual e não cabe no dia dele. O sistema passa a fazê-la inteira e entrega o resultado no WhatsApp.

## Objetivos

- Avisar quando uma ação da lista **cair 4% ou mais no dia** ou **5% ou mais em 2 pregões**.
- Avisar o quanto antes, ainda durante o pregão, **no máximo uma vez por dia para cada empresa**.
- Junto do aviso, mostrar as negociações de controladores, conselho e diretoria nos últimos 12 meses divulgados.
- Uma vez por mês de referência, resumir as negociações das empresas acompanhadas.

## Não-objetivos

- Registrar a análise no Evernote.
- Avisar sobre altas.
- Recomendar compra ou venda, ou identificar pessoas (a fonte só informa o grupo).

## Anti-objetivos

- Tantas mensagens que o usuário passe a ignorá-las.
- Dar a entender que os dados são do dia da queda.
- Prejudicar os avisos de comunicados que já funcionam.
- Expor a lista de empresas (o repositório é público).

## Restrições

- **Os dados são mensais.** As empresas entregam o formulário até por volta do dia 10 do mês seguinte, e o arquivo da CVM pode demorar mais alguns dias para trazê-lo.
- As cotações vêm de fonte gratuita, sem garantia de funcionamento e possivelmente com atraso.
- O monitor roda a cada 10 minutos, e o GitHub pode atrasar algumas execuções. O aviso sai em minutos, não em segundos.

## Quantidade de avisos

Simulação com 7 ações da B3, em 245 pregões até 23/12/2026, usando a mínima de cada dia:

| Medida | Resultado |
|---|---|
| Avisos por ação, por ano | média de 22 (de 10 a 44) |
| Estimativa para 10 empresas parecidas | cerca de 220 por ano |
| Dias com ao menos um aviso, nas 7 ações | 94 de 245 |
| Máximo em um mesmo dia, nas 7 ações | 6 |
| Avisos em que a ação fechou acima do limite | 73 de 155 (47%) |

O último número é o custo de avisar cedo: em quase metade dos casos, a queda diminui até o fechamento. A simulação supõe que toda mínima seja captada; na prática, quedas muito rápidas podem escapar entre duas checagens.

## Abordagens consideradas

1. **Escolhida: ampliar o Monitor de RI.** Aproveita a lista de empresas, o WhatsApp e a execução na nuvem. Exige cuidado para não afetar o que já funciona.
2. **Programa separado.** Isola falhas, mas duplica configuração, lista e manutenção.
3. **Agente de IA agendado que pesquisa a cada dia.** Flexível, mas custa mais e pode errar números que um cálculo simples acerta sempre.

## Decidido pelo usuário

- Limites de 4% no dia e 5% em 2 pregões, somente para quedas.
- Um aviso por dia para cada empresa, o mais cedo possível.
- Abordagem 1, com entrega só pelo WhatsApp.

## Design

### Aviso de queda

1. Durante o pregão, a cada execução (cerca de 10 minutos), buscar a cotação atual de cada ação.
2. Comparar com o fechamento anterior e com o fechamento de 2 pregões antes.
3. Se atingir um dos limites e a empresa ainda não tiver sido avisada no dia, somar as negociações dos últimos 12 meses divulgados e enviar na hora.
4. Marcar a empresa como avisada só depois do envio dar certo. No pregão seguinte, ela pode gerar novo aviso.
5. Se a lista tiver mais de uma ação da mesma empresa, vale a primeira que atingir o limite.
6. Uma última checagem depois do fechamento usa a mínima do dia, para não perder quedas ocorridas entre execuções.

Exemplo (valores ilustrativos):

```
📉 ABCD3 · -4,2% hoje · -5,6% em 2 pregões
R$ 10,00 às 11:20

Negociações no mercado, dez/25 a nov/26:
• Controladores: venderam 1.000.000 (R$ 10 mi), compraram 50.000
• Conselho: sem negociações
• Diretoria: venderam 5.000 (R$ 50 mil)
Último mês com negociação: out/26

⚠️ Dados até nov/26; não incluem dezembro.
📄 Formulário: <link CVM>
```

### Resumo mensal

Quando o arquivo da CVM trouxer um novo mês, enviar as empresas acompanhadas que tiveram compra ou venda no mercado e listar em uma linha as que não tiveram. Entregas que aparecerem depois entram em um complemento, sem repetir as anteriores.

### Regras de cálculo

- Fonte: dados abertos da CVM, conjunto VLMO, arquivos do ano corrente e do anterior.
- Considerar só ações da própria companhia e a versão mais recente de cada formulário.
- "Compra" e "venda" são apenas operações à vista no mercado. Outras entradas e saídas (transferências, planos de remuneração, desligamentos) aparecem em linha separada, quando existirem.
- Os números são calculados por código, sem IA.

### Falhas

- Sem cotação ou sem dados da CVM: tentar de novo nas execuções seguintes. Se o dia terminar sem sucesso, avisar no WhatsApp uma vez.
- Cotação que não seja do pregão de hoje não gera aviso.
- Se a análise da CVM falhar, enviar a queda com a nota "movimentações indisponíveis".
- Uma falha nesta parte nunca impede o envio dos comunicados.
- Na primeira execução, não enviar resumos de meses antigos.

## Chamadas que fiz (o usuário pode corrigir)

- "O mais breve possível" significa o mais cedo possível, durante o pregão. O texto também é curto.
- Checagem final pela mínima do dia.
- Usar a mesma lista de empresas do Monitor de RI.
- Os limites são configuráveis sem mexer no código.
- Quando houver provento descontado no período, indicar isso no aviso, pois parte da queda pode vir dele.

## Deixado para quem for construir

- **Primeira tarefa: testar as fontes a partir do GitHub Actions.** Yahoo Finance e dados abertos da CVM responderam a partir do PC do usuário, mas não foram testados na nuvem. Medir também o atraso das cotações. A alternativa precisa ter preço durante o pregão; o arquivo oficial da B3 é diário e só serve para os fechamentos.
- Guardar no estado só chaves com sal, sem tickers, e manter tickers fora dos logs.
- Estrutura do código e testes, seguindo os padrões do projeto.
