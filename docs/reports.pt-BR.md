# Relatórios

[Início](../README.pt-BR.md) · [English](reports.md) · [Privacidade e tratamento de dados](privacy.pt-BR.md)

Execute os exemplos na raiz do repositório com a [demo local](../README.pt-BR.md#início-rápido) em execução.

## Exportação de relatórios

Gere um relatório quando precisar. O terminal interativo oferece um destino
depois da execução e da limpeza Docker. Pressione Enter para pular. Em
automação, indique um arquivo novo com `--report`:

```console
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --report resultado.json --report-detail technical
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 201 --case GET /health 200 --on-failure fail-fast --report parcial.html
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --report resultado.csv --report-detail technical
```

Use `.json` para integração, `.html` para consulta offline, `.csv` para planilhas
ou `.pdf` para compartilhamento e impressão. O perfil padrão
`summary` mostra as contagens, o status esperado e observado e os motivos
dos casos não executados. O perfil `technical` acrescenta evidências disponíveis
e recomendações baseadas no resultado. Os quatro formatos usam o mesmo modelo.
Os números dos casos indicam suas posições no plano. O relatório omite IDs
personalizados, URLs, valores de query, cabeçalhos e corpos. Um resultado
desconhecido permanece assim.

O destino precisa ser um arquivo novo em um sistema de arquivos local que
suporte links físicos. O nome final só aparece após a gravação completa.
O total executado inclui tentativas interrompidas, cujo desfecho permanece
desconhecido. O horário corresponde ao início do comando. A duração do motor
exclui a validação, a confirmação e a inicialização do Docker. O status HTTP
configurado é apresentado separadamente da validação OpenAPI da resposta.

Os diagnósticos de exportação saem em stderr. Se a exportação falhar, o código
de saída dos testes e o resumo no terminal são preservados, inclusive o código
`0` quando todos passam. Uma automação que depende do relatório deve usar um
destino novo e verificar a criação do arquivo além do código de saída.

### Colunas do CSV e importação em planilhas

O cabeçalho tem ordem fixa de colunas em cada perfil. A primeira linha de dados
tem `row_type=run`. As próximas têm `row_type=case` e seguem a ordem do plano.

| Aplicação | Colunas |
|---|---|
| Todas as linhas | `row_type`, `schema_version`, `detail` |
| Execução | `started_at_utc`, `started_at_scope`, `target`, `duration_seconds`, `duration_scope`, `policy`, `exit_code`, `stop_reason`, `planned`, `executed`, `count_<outcome>`, `limitations` |
| Caso | `case`, `method`, `outcome`, `expected_http`, `status_expectation_source`, `observed_http`, `reason`, `diagnostic` |
| Só no técnico, execução | `trialchimp_version`, `openapi_sha256`, `run_recommendation` |
| Só no técnico, caso | `response_origin`, `contract_selected`, `rule`, `expected_kind`, `observed_kind`, `recommendation` |

Células vazias indicam dados indisponíveis ou que não se aplicam. Use `outcome`
e `reason` para distinguir casos não enviados de requisições interrompidas com
desfecho desconhecido. Os booleanos do perfil técnico usam `true` ou `false`.

No Excel ou no LibreOffice Calc, importe o arquivo como UTF-8 e escolha vírgula
como separador e aspas duplas como delimitador de texto. Use a janela de
importação se a configuração regional adotar ponto e vírgula por padrão.
O arquivo usa UTF-8 com BOM e CRLF. A exportação coloca todas as células entre
aspas e adiciona o prefixo `Text: ` a textos que possam ser lidos como fórmulas.
Algumas planilhas convertem datas e números automaticamente. Importe colunas de
identificadores e de horário UTC como texto para preservar sua representação.
O campo `duration_seconds` usa ponto decimal (`1.234` equivale a 1,234 segundo).
Se a configuração regional usar vírgula decimal, importe a coluna com uma
localidade que use ponto decimal, como Inglês (Estados Unidos), ou como texto
para preservar o valor original.
As proteções do CSV se aplicam ao arquivo exportado com o separador e o
delimitador indicados. Edições ou mudanças na importação podem alterar a
interpretação das células.

### PDF para compartilhamento e impressão

Instale a dependência opcional de PDF a partir da raiz do repositório:

```console
python -m pip install -e ".[pdf]"
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --report resultado.pdf --report-detail technical
```

Omita `--report-detail` para o perfil resumido. O PDF usa páginas A4, repete o
cabeçalho da tabela nas páginas seguintes e distingue tentativas interrompidas
de casos não iniciados. A geração é local, sem navegador ou recursos externos.
Se a dependência estiver indisponível, a exportação informa o problema em
stderr e preserva o código de saída dos testes. O PDF usa texto selecionável
e estados identificados por palavras. A conformidade com PDF/A ou PDF/UA não
foi certificada.
