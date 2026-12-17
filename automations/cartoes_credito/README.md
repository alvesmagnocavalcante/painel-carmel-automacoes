# Conferência de cartões de crédito

No portal, acesse **Cartões de crédito**. A colaboradora exporta a fatura XLSX
no Itaú e usa **Carregar fatura XLSX**. O portal lê as transações e consulta
os lançamentos do CMFlex no período correspondente. Se necessário, o período e
a empresa podem ser corrigidos em **Busca no CMFlex**. A consulta usa a view
`cmflex.pagamentos_cartao_credito` e a contagem real dos anexos em
`cmflex.documentos_anexos`, vinculados por `iddocumentocapcarbase` e `fkempresa`.
Cada lançamento do CMFlex é atribuído a no máximo uma linha da fatura (ou a um
grupo de compras do mesmo dia, cartão e descrição). Primeiro valem os vínculos já
salvos na conferência; depois, entre os pares com o mesmo valor, ganha o de mesmo
favorecido, aprovado, individual e com a data mais próxima. Assim um lançamento
nunca faz duas linhas parecerem lançadas, e cada item da fatura fica em
exatamente uma situação: **Lançados** (aprovado ou localizado manualmente),
**Sem aprovação** (existe no CMFlex como `Não Aprovado` ou `Sem BPM`) ou
**Não lançados**. Lançamentos `Reprovado` não contam como lançados: a linha fica em
**Não lançados** com o aviso "Lançamento N reprovado no CMFlex". Na tela, cada item
mostra abaixo da descrição uma linha curta com essa situação. No XLSX, as colunas do CMFlex mostram o lançamento atribuído;
a coluna **Atenção** avisa quando só o valor coincide, quando há outros candidatos
livres ou quando o valor já foi atribuído a outra linha. A atribuição é uma
sugestão e exige conferência do documento antes de marcar **Conferido**.
A busca também traz os documentos em aberto (`cmflex.documentos_em_aberto`) lançados
com outra forma de pagamento. Eles contam quando a forma está em branco ou quando o
favorecido corresponde à descrição da fatura; a coluna **Atenção** pede para corrigir
a forma para cartão no CMFlex. Compras parceladas ("04/04") também são comparadas
com o valor total (parcela × número de parcelas). Lançamentos com data mais de 30
dias anterior à compra não são atribuídos (provavelmente são de fatura anterior), e
lançamentos já marcados **Conferido** em outra fatura da mesma empresa ficam fora da
atribuição automática, exceto os de compras parceladas.
O conteúdo (`bytea`) é carregado somente ao abrir um lançamento, com o mesmo
visualizador e limite de 20 MB usados no Borderô.

Abra cada item da fatura. A tela sugere lançamentos internos da mesma empresa
e com o mesmo valor, ordenados pela data mais próxima. No download, as abas
**Lançados**, **Sem aprovação** e **Não lançados** seguem a mesma atribuição da tela.
A coluna **Soma no mesmo dia** mostra o total uma vez, na última linha do grupo,
sem duplicar o total da fatura. Ao fim da aba **Lançados**, o resumo soma os
totais das três abas e mostra o total da fatura.
Essas abas indicam candidatos da busca atual; não comprovam se um item foi
lançado. Se localizar o lançamento
diretamente no CMFlex, marque **Localizado no CMFlex** e informe onde foi visto;
essa marcação manual não cria vínculo nem equivale a **Conferido**. Para uma compra, compare
o documento antes de marcar **Conferido**; sem correspondência, registre
**Pendente** com motivo quando precisar investigar. Anuidades, IOF e demais
encargos identificados na fatura podem ser marcados manualmente como
**Encargo conferido**, sem vínculo com lançamento interno. Essa opção não é
oferecida para compras comuns. Nenhuma correspondência ou encargo é confirmado
automaticamente. **Baixar resultado** gera um novo XLSX; se ainda houver itens
sem revisão, o botão indica **Baixar parcial**. A fatura original não é alterada.
As marcações valem apenas na sessão atual e não são gravadas no CMFlex.

O filtro da lista permite ver todos os itens, os lançados, os sem aprovação e os
não lançados (as mesmas três situações do XLSX) ou os encargos. Ele não altera as marcações nem o XLSX exportado. A busca depende
da empresa e do período consultados.

Os anexos da consulta são PDFs do **CMFlex**, não a fatura do **Itaú** descrita no
procedimento `CONFERÊNCIA DOS CARTÕES DE CRÉDITO.docx`. O portal não solicita
credenciais bancárias nem importa PDF de fatura. O XLSX enviado é limitado a
5 MB, lido em diretório temporário e apagado após a leitura. As transações
permanecem em memória durante a sessão para revisão e exportação. A importação
foi validada com o formato da fatura fornecida; alterações no layout do Itaú
devem ser testadas antes de usar a conferência.
