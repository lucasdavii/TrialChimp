# Guia da CLI

[Início](../README.pt-BR.md) · [English](cli.md) · [Relatórios](reports.pt-BR.md) · [Docker](docker-and-validation.pt-BR.md)

Execute os comandos na raiz do repositório. Para usar a API em `http://127.0.0.1:8000`, inicie a [demo local](../README.pt-BR.md#início-rápido).

## Utilização da CLI

Exibir os comandos disponíveis:

```bash
python -m trialchimp --help
```

Consultar a versão instalada:

```bash
python -m trialchimp --version
```

Execute `python -m trialchimp` para ver a orientação inicial ou
`python -m trialchimp --help` para consultar os comandos e o link da documentação.

Descobrir endpoints pela URL exata do documento.

```bash
python -m trialchimp scan --url http://127.0.0.1:8000/openapi.json
python -m trialchimp scan --compact --url http://127.0.0.1:8000/openapi.json
```

Trecho da saída da demo local, com código `0`:

```text
Discovered operations: 6
No endpoints were executed.
```

Após construir as duas imagens Docker, use
`python -m trialchimp scan --project examples/demo_api` para descobrir a
demonstração pelo ambiente controlado. A saída ordena métodos, caminhos e
parâmetros, com localização e obrigatoriedade. A descoberta lê OpenAPI
3.0 ou 3.1 em JSON e não chama os endpoints listados. Aceita referências
locais de parâmetros e rejeita referências em Path Items ou referências
externas necessárias à descoberta. O limite é de 2 MiB tanto para os
dados recebidos quanto para os dados decodificados. São aceitos dados
sem compressão ou gzip com um único membro. O timeout de `scan` (30
segundos por padrão) limita toda a obtenção do documento.

Por padrão, `scan` e `check` usam a saída explicativa. `scan` mostra
o total de operações, explica os rótulos dos parâmetros e exibe as
descrições disponíveis. `check` inclui o significado padrão dos códigos
HTTP conhecidos. Use `--compact` para obter a saída concisa anterior.

Executar o comando de disponibilidade:

```bash
python -m trialchimp check --url http://127.0.0.1:8000/health --timeout 30
python -m trialchimp check --url http://127.0.0.1:8000/missing
```

A demo retorna `HTTP 200 OK` com código `0` para `/health` e
`HTTP 404 Not Found` com código `1` para `/missing`. Um servidor inacessível
gera um diagnóstico de conexão e código `1`.

O `check` envia um GET e exibe o status HTTP. Ele verifica certificados
HTTPS, faz conexão direta sem usar proxies do ambiente e não segue
redirecionamentos. O timeout é um inteiro positivo em segundos, tem
padrão de 30 e se aplica por operação HTTPX. A verificação termina após
receber os cabeçalhos. Ela não valida o corpo completo nem regras de negócio.
Informe uma URL HTTP ou HTTPS absoluta e sem credenciais embutidas. A CLI
não exibe a URL nem o corpo da resposta.

| Código de saída | Resultado |
|---|---|
| `0` | `check` recebeu HTTP 2xx ou `scan` concluiu a descoberta |
| `1` | Falha HTTP ou de comunicação, documento OpenAPI inválido ou falha na operação Docker |
| `2` | Argumentos inválidos ou ausentes |

### Autenticação interativa de APIs

Use `--auth bearer` ou `--auth api-key` com uma URL HTTPS direta. Substitua os
endereços de exemplo por uma API que você tenha autorização para testar.

```console
python -m trialchimp check --url https://qa.example.com/health --auth bearer
python -m trialchimp test --url https://qa.example.com --case GET /health 200 --auth api-key
```

Digite a credencial na solicitação sem eco. Bearer usa `Authorization` e API
Key usa `X-API-Key`. A credencial só é usada durante esse comando. O terminal
precisa oferecer entrada sem eco. O comando é interrompido se não puder
solicitar a credencial com segurança. Mantenha segredos fora de argumentos,
URLs, arquivos de suíte e relatórios.

A autenticação é limitada a `check --url` e `test --url`. O esquema HTTPS,
o host normalizado e a porta efetiva precisam corresponder à origem selecionada.
A verificação do certificado permanece ativa e redirecionamentos não são
seguidos. A demo Docker, a descoberta e a execução não interativa não usam
credenciais de API. As suítes mantêm as regras de seleção e confirmação.
Contratos de resposta continuam no subconjunto OpenAPI atual. A opção não
interpreta esquemas de segurança do OpenAPI.

`check` mostra HTTP 401 ou 403 quando recebido e retorna código 1. Em `test`,
cada caso continua comparando o status observado com o esperado configurado.
Entrada de autenticação inválida retorna 2, e interrupção retorna 130.
Se o transporte autenticado falhar ao abrir, nenhuma requisição é enviada.
Uma falha de encerramento preserva o status HTTP observado ou os casos
concluídos. Ambas são informadas sem detalhes da conexão e retornam 1.
Interrupção ou parada solicitada pelo usuário mantém o código 130.

### Testes de fumaça

Com a demo local em execução, selecione o método, caminho e status esperado de cada caso:

```bash
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --case HEAD /openapi.json 200
```

Use uma origem HTTP(S) autorizada, sem caminho-base, query ou credenciais.
O comando aceita até 20 casos explícitos `GET` ou `HEAD`, com caminhos
absolutos simples e status esperados de 200 a 599. O plano inteiro é
validado antes de qualquer requisição. O timeout por requisição fica entre
1 e 30 segundos e o orçamento total dos casos é de 30 segundos. A leitura
termina nos cabeçalhos da resposta, sem redirecionamentos ou novas tentativas.

O código `0` indica que todos os casos passaram, `1` indica falha na execução
e `2` indica entrada inválida. Casos que não puderam iniciar dentro do
orçamento aparecem como não executados. A saída identifica casos pela ordem
e omite URLs, caminhos, cabeçalhos e corpos. Após construir as imagens da
demo confiável, use `--project examples/demo_api` no lugar de `--url`.

### Testes de contrato da resposta

Com a demo em execução, valide a resposta JSON usando um contrato OpenAPI local.

```bash
python -m pip install -e ".[contract]"
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --openapi examples/contracts/health.json
```

O motor compila todos os casos selecionados antes de iniciar o Docker ou enviar requisições.
O status exato tem precedência sobre uma faixa como `2XX`, seguida de `default`.
O subconjunto OpenAPI JSON 3.0 e 3.1 aceita tipos escalares, objetos, arrays
homogêneos, propriedades obrigatórias e adicionais, enumerações escalares, limites
de tamanho e valor e tipos anuláveis. Referências a componentes nomeados devem
ser locais e acíclicas. Um parâmetro de caminho deve ocupar um segmento inteiro.
Parâmetros escalares opcionais de query e cabeçalho são omitidos. Um parâmetro
obrigatório que a CLI não consegue fornecer impede a execução do plano.
A origem vem sempre da CLI.

A resposta deve corresponder ao tipo de mídia e ao esquema JSON selecionados, ou
ter corpo vazio quando exigido. Regras incompatíveis como `anyOf`, `pattern`,
formatos, cabeçalhos de resposta ou autenticação interrompem a preparação (código 2).
Divergências observadas e validações inconclusivas retornam 1, com diagnósticos distintos.
Respostas comprimidas são inconclusivas. Documento e corpo têm limites individuais
de 2 MiB, 20 mil valores e 64 níveis. Compilação e validação do corpo têm orçamentos
cooperativos separados de dois segundos. A leitura também consome o timeout do caso.
Sem `--openapi`, os testes de fumaça continuam verificando somente o status.

### Autoria de suítes

Para criar uma suíte reutilizável para qualquer um dos dois alvos, gere um modelo JSON ou use a criação assistida:

```console
python -m trialchimp suite init --output demo.json
python -m trialchimp suite init --guided --output meus-testes.json
python -m trialchimp test --url http://127.0.0.1:8000 --suite demo.json --case-id health-is-ok
python -m trialchimp test --project examples/demo_api --suite demo.json --group smoke
```

O formato 1 inclui instruções e exemplos inativos em `_instructions` e `_examples`. A criação exige um arquivo novo.
Em cada grupo, edite `request` e `expect` dos casos. GET e HEAD aceitam dados escalares sintéticos em
`path_params` (segmentos inteiros como `{id}`), `query` e `headers`. Os cabeçalhos de entrada permitidos são
`Accept-Language`, `X-Demo-Header` e `X-Test-Label`. Corpos de requisição estão fora do subconjunto.
Defina `expect.status` e acrescente verificações como `{"op":"header_present","name":"Content-Type"}`
ou `{"op":"json_equals","pointer":"/status","value":"ok"}`. Um ponteiro vazio verifica o JSON inteiro.
Use `expect.contract` igual a true e um arquivo local em `--openapi` para verificar também o contrato.

Use IDs sintéticos com até 48 caracteres, começando por letra ASCII minúscula e contendo letras minúsculas,
dígitos ou hífens. Cada ID de caso deve ser único na suíte. Os seletores de grupo e caso podem ser repetidos.
O arquivo inteiro é validado antes que a seleção seja executada uma vez, na ordem do arquivo. No modo interativo, digite `RUN` para confirmar.
O assistente oferece exemplos e permite corrigir cada campo sem descartar as respostas anteriores. A prévia
mostra os moldes de rota, o status esperado, os cabeçalhos verificados e os ponteiros JSON. Valores de parâmetros
de caminho, consulta, cabeçalhos de entrada e comparações JSON ficam ocultos. Use nomes de rota e IDs sintéticos.
Cada suíte admite até 256 KiB e 20 casos. Recusar retorna 130 e uma execução sem terminal interativo retorna 2.

### Políticas de falha e resultados parciais

Use `test --on-failure interactive` em um terminal para consultar detalhes,
continuar até a próxima falha, executar todos os casos restantes ou parar.
Os detalhes vêm do resultado registrado e nenhuma requisição é repetida.
O menu aparece se ainda houver casos a executar. Suítes usam esse modo por
padrão e exigem `RUN`. Casos avulsos com `--case` usam `continue` por padrão.

Use `--on-failure continue` ou `--on-failure fail-fast` para automatizar GET
e HEAD, inclusive em suítes. Esses modos dispensam entrada interativa. POST
continua exclusivo da demo Docker confiável, em modo interativo e com `RUN`.

A execução tem orçamento de 30 segundos. Os menus compartilham até 60 segundos
separados para investigação. Ambos respeitam o tempo restante do watchdog
Docker de 120 segundos. Uma sessão expirada encerra a execução sem reinício.
O resumo preserva resultados concluídos e informa por que os demais casos não
rodaram. Ctrl+C ou uma parada solicitada sai com 130. Uma requisição cancelada
em trânsito tem resultado desconhecido. Fail-fast, falhas e expiração saem
com 1. Sucesso retorna 0 e entrada inválida retorna 2.

### POST controlado na demo Docker

```console
python -m trialchimp build-demo --project examples/demo_api
python -m trialchimp test --project examples/demo_api --suite examples/suites/registrations.json --group registration --openapi examples/contracts/registrations.json
```

A prévia identifica os casos que podem modificar dados e oculta os corpos JSON.
Digite `RUN` para iniciar uma sessão isolada e limpa. A suíte de exemplo envia
quatro requisições na ordem do arquivo e espera HTTP 201 na criação, 409 ao
repetir o nome e 422 para entradas ausentes ou inválidas. O nome de usuário
deve ser uma string de 3 a 32 caracteres, distingue maiúsculas de minúsculas
e o cadastro rejeita propriedades adicionais.

Defina o corpo da requisição em `request.body` no JSON da suíte com dados
sintéticos. O suporte se limita a `POST /registrations` na demo confiável em
Docker. A opção `--url` não autoriza POST, mesmo em loopback. Cada corpo tem
limite de 16 KiB, 16 níveis e 1.024 nós. O motor verifica a resposta e inspeciona
o esquema do pedido, permitindo entradas deliberadamente inválidas. O cadastro
em memória dura uma execução. Selecione o grupo inteiro para verificar a
duplicidade. Reconstrua a imagem da demo confiável após atualizar o projeto.
Consulte o [guia do Docker](docker-and-validation.pt-BR.md#atualização-de-segurança-do-haproxy) para a imagem fixada do HAProxy e suas limitações.

### Sugestões de testes via OpenAPI

```console
python -m pip install -e ".[contract]"
python -m trialchimp suite suggest --openapi examples/contracts/health.json
python -m trialchimp suite suggest --openapi examples/contracts/health.json --case-id case-1 --output sugeridos.json
python -m trialchimp test --url http://127.0.0.1:8000 --suite sugeridos.json --group suggested --openapi examples/contracts/health.json
```

O comando `suite suggest` lista opções sem usar a rede. **Ready** indica que a
operação pode ser exportada sem entradas. **Needs-input** indica que falta um
parâmetro obrigatório ou que o documento não define um único status exato de
sucesso. **Incompatible** indica operação ou contrato fora do subconjunto suportado.

Exporte somente os IDs escolhidos. Para um caso com status documentado e parâmetros
obrigatórios, forneça `--inputs entradas.json`, por exemplo
`{"case-3":{"path_params":{"id":7},"query":{"limit":5}}}`. Use seus próprios valores sintéticos.
O TrialChimp não preenche valores com exemplos ou padrões do OpenAPI. A exportação
inclui validação de contrato por padrão. Use `--smoke` para exportar somente a
verificação de status e omita `--openapi` ao executar essa suíte.
A prévia ainda exige `RUN` antes de qualquer requisição. Use o mesmo documento na
listagem e na exportação, pois os IDs refletem a ordem das operações. A exportação
rejeita expectativas de status indefinidas, esquemas incompatíveis e parâmetros
que selecionem outra rota. Ela registra o SHA-256 do OpenAPI e o método, caminho e
status exatos de cada expectativa. Se o arquivo OpenAPI mudar, gere as sugestões
novamente. Parâmetros numéricos preservam a precisão em
texto para envio via HTTP. A suíte serializada é validada antes da criação do arquivo.
O subconjunto aceita OpenAPI JSON local 3.0/3.1, GET e HEAD.
