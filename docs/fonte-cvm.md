# Fonte de dados — CVM (RAD/Empresas.NET) e B3

Investigado em 2026-12-12, a partir de um PC no Brasil.

## Lista de documentos (CVM RAD)

`POST https://www.rad.cvm.gov.br/ENET/frmConsultaExternaCVM.aspx/ListarDocumentos`
Header `Content-Type: application/json; charset=utf-8`. Corpo:

```json
{"dataDe":"11/12/2026","dataAte":"12/12/2026","empresa":"","setorAtividade":"-1",
 "categoriaEmissor":"-1","situacaoEmissor":"-1","tipoParticipante":"1,2","dataReferencia":"",
 "categoria":"IPE_-1_-1_-1","periodo":"2","horaIni":"","horaFim":"","palavraChave":"",
 "ultimaDtRef":"false","tipoEmpresa":"0","token":"","versaoCaptcha":""}
```

- `categoria: IPE_-1_-1_-1` = todas as categorias IPE; `periodo: 2` = intervalo de datas (dd/mm/aaaa, datas inteiras).
- Uma chamada traz **todas** as empresas do período (≈70 documentos/dia). Filtramos por código CVM no cliente: uma requisição por execução.
- Resposta: `{"d": {"temErro": bool, "msgErro": str, "dados": str}}`. `dados` = registros separados por `&*`, campos separados por `$&`:

| idx | conteúdo | exemplo |
|----|----|----|
| 0 | código CVM | `00951-2` |
| 1 | nome da companhia | `PETROLEO BRASILEIRO S.A. PETROBRAS` |
| 2 | categoria | `Fato Relevante` |
| 3 | tipo | ` - ` |
| 4 | assunto (com `<spanOrder>`) | |
| 5 | data de referência | |
| 6 | data/hora de entrega (horário de Brasília) | `<spanOrder>20261211</spanOrder> 11/12/2026 20:24` |
| 7 | status | `Ativo` / `Inativo` (versão substituída) |
| 8 | versão | `2` |
| 9 | modalidade | `AP` apresentação / `RE` reapresentação |
| 10 | HTML de ações; contém `OpenDownloadDocumentos('<seq>','<versao>','<protocolo>','IPE')` | |
| 11 | assunto em texto puro (pode ter tabs) | |

- ID único do documento: número de protocolo (cada versão tem o seu).
- Link para o usuário: `https://www.rad.cvm.gov.br/ENET/frmExibirArquivoIPEExterno.aspx?NumeroProtocoloEntrega=<protocolo>` (200, público).
- PDF: `https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx?Tela=ext&numSequencia=<seq>&numVersao=<versao>&numProtocolo=<protocolo>&descTipo=IPE&CodigoInstituicao=1`. O content-type vem `text/html`, mas os bytes começam com `%PDF`.

## Ticker → código CVM (B3)

`GET https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetInitialCompanies/<base64(json)>`
com json `{"language":"pt-br","pageNumber":1,"pageSize":120,"company":"<RAIZ>"}`, onde RAIZ = as 4 primeiras letras do ticker (PETR4 → PETR).

- Resposta: `results[]` com `codeCVM` (`"9512"`), `issuingCompany` (`"PETR"`), `companyName`. A busca também casa com o nome da empresa, então escolhemos o resultado com `issuingCompany == RAIZ`.
- Correspondência: `int(digitos("00951-2")) == int("9512")`.
- FIIs (ex.: HGLG) não aparecem (0 resultados) e viram "desconhecidos". Units de empresas (TAEE11) são encontradas pela raiz.

## Acesso a partir do GitHub Actions

Confirmado em 2026-12-12: o workflow `probe.yml` (runner `ubuntu-latest`) terminou com sucesso, então CVM e B3 responderam com JSON válido a partir do GitHub. Não é preciso servidor no Brasil.

## CallMeBot

O limite de tamanho não está documentado de forma confiável. Usamos `MAX_LEN = 1500` caracteres.

## Negociações de controladores e diretoria (VLMO)

Dados abertos: `https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/VLMO/DADOS/vlmo_cia_aberta_<ANO>.zip` (conferido em 2026-12-24). CSVs em latin-1, separados por `;`.

- `vlmo_cia_aberta_<ANO>.csv`: um registro por formulário mensal. Liga `Codigo_CVM` a `CNPJ_Companhia` e traz `Link_Download`.
- `vlmo_cia_aberta_con_<ANO>.csv`: as movimentações. Elo: `CNPJ_Companhia` + `Data_Referencia` + `Versao`.
- Reapresentações repetem o mês inteiro com `Versao` maior; vale a maior versão que tenha linhas.
- Usamos `Tipo_Empresa = Companhia`, ativos `Ações` e `Units`, e só `Compra à vista` e `Venda à vista` como negociação de mercado.
- As empresas entregam até por volta do dia 10 do mês seguinte. O arquivo é regerado depois disso (o visto em 24/12 era de 20/12).
- A fonte informa o grupo (controlador, conselho, diretoria), não o nome da pessoa.
- Limite conhecido: em casos raros a própria CVM repete negociações. Em 2026, 4 de 1.493 séries com saldo comparável tinham o fluxo dobrado. Não corrigimos, porque negócios idênticos também podem ser legítimos; o aviso traz o link do formulário.

## Relatório Proventos

Categoria IPE `Relatório Proventos` da mesma consulta do RAD (conferido em 2026-12-25; 734 em 12 meses). PDF padronizado:

- Ação pelo ISIN: `ACNOR` → 3, `ACNPR` → 4, `ACNPA` → 5, `ACNPB` → 6, `ACNPC` → 7, `CDAM` e `UNT` → 11. BDRs, debêntures e recibos são ignorados.
- Valor bruto com 11 casas decimais, que o PDF quebra em duas linhas em qualquer ponto.
- `Protocolo Provento` nem sempre identifica o provento: na reapresentação (`Versão` maior) o número às vezes muda (30 casos em 12 meses ainda antes da data com). Nesses casos o radar liga as versões pela empresa e pela data de aprovação. Mais raro: uma empresa usou o mesmo número para proventos com datas com diferentes. A consulta lista só a última versão.
- Parcelados: a tabela traz o total; as parcelas vêm depois, às vezes sem data e às vezes repetidas por classe.
- Não informa se é dividendo ou JCP, nem traz link para o anúncio original.
- Muitos downloads simultâneos fazem a CVM devolver HTML no lugar do PDF; baixar um por vez.
