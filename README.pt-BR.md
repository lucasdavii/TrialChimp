# TrialChimp

[English](README.md) | **Português (Brasil)**

**Ferramenta de Testes e Confiabilidade de APIs**

O TrialChimp é um projeto em desenvolvimento, criado para
simplificar testes de APIs, descoberta automatizada de
endpoints e análise de confiabilidade.

## Estado do Desenvolvimento

v0.1.0 — Prova de conceito experimental

O TrialChimp é um projeto de portfólio em desenvolvimento. O proprietário
aprovou funcionalmente a v0.1.0 no ambiente testado com Windows e Docker Desktop.
O projeto ainda não adota uma licença de código
aberto. Componentes de terceiros mantêm suas próprias condições.
Consulte [Componentes de terceiros](THIRD_PARTY.md).

Funcionalidades implementadas:

- Interface de linha de comando (CLI) em Python.
- Arquitetura de subcomandos.
- Validação de URLs HTTP(S) e de timeout inteiro positivo.
- Consulta da versão instalada.
- Verificação de disponibilidade HTTP com HTTPX e API FastAPI local de demonstração.
- Testes unitários e de integração da CLI.
- Instalação editável e dependências de desenvolvimento.

O comando `scan` descobre operações via OpenAPI. O fluxo Docker executa a
demonstração em rede interna isolada e publica um proxy reverso dedicado
em loopback.

## Requisitos

- Python 3.13 ou superior
- Git

## Configuração do Ambiente de Desenvolvimento

Na raiz do repositório, crie e ative um ambiente virtual. No PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

No Linux, execute `python -m venv .venv` e `source .venv/bin/activate`.
Instale a CLI com `python -m pip install -e .`. Para desenvolvimento,
use os comandos de instalação e execução em [Testes](#testes).

### Demonstração local sem Docker

Instale as dependências da demo no mesmo ambiente. Isso também instala
FastAPI e Uvicorn para os testes de integração HTTP.

```bash
python -m pip install -r examples/demo_api/requirements.txt
```

Inicie a API de demonstração em outro terminal, a partir da raiz do repositório.

```bash
python -m uvicorn --app-dir examples/demo_api app:app --host 127.0.0.1 --port 8000 --no-access-log
```

A API expõe `GET /health` e `GET /items/42?include_details=true`.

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
Discovered operations: 5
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
O arquivo inteiro é validado antes da prévia. Digitar `RUN` no terminal executa a seleção uma vez, na ordem do arquivo.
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

### Exportação de relatórios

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

#### Colunas do CSV e importação em planilhas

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

#### PDF para compartilhamento e impressão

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
A atualização de segurança do HAProxy continua pendente.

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

### Demonstração em Docker

Instale o extra Docker e use um Docker Engine Linux local **28.0.0 ou
superior**, com cgroup v2 e seccomp padrão. O Engine precisa informar uma
versão estável. No Windows, o TrialChimp usa o endpoint Linux local do
Docker Desktop. A aceitação foi validada no Windows x86-64 com Docker
Desktop e Engine 29.10.2. Outras plataformas ficam fora do ambiente validado.

O HAProxy permanece fixado na versão 3.2.29 enquanto a imagem oficial
corrigida estiver indisponível. Este fluxo destina-se à demonstração local.

```bash
python -m pip install -e ".[dev,docker]"
python -m trialchimp build-demo --project examples/demo_api
python -m trialchimp check --project examples/demo_api
```

O `build-demo` constrói as imagens da demonstração e do HAProxy com bases
fixadas por digest. A imagem da API instala somente as wheels fixadas por
versão e hash em `examples/demo_api/requirements.lock`. O `requirements.txt`
mantém as faixas de dependências para rodar a demonstração localmente.
O `check --project` usa as imagens locais e aceita
apenas os arquivos conhecidos da demonstração. A API se conecta somente à
rede interna isolada da sessão. O HAProxy se conecta a essa rede e a uma
rede de entrada separada. O Engine publica apenas uma porta dinâmica do
HAProxy, vinculada a `127.0.0.1`.

O HAProxy escuta na interface de entrada e encaminha para o endereço fixo
da API naquela sessão. Preserva status da aplicação, método, caminho em
formato de origem, query, corpo e cabeçalhos de ponta a ponta. Rejeita
CONNECT, Upgrade e destinos em formato absoluto, trata cabeçalhos
hop-by-hop e reserva `X-TrialChimp-Origin` para distinguir respostas
da API das geradas pelo proxy. Um marcador ausente ou inválido indica
origem indeterminada. O enquadramento HTTP e os cabeçalhos de conexão
podem mudar no encaminhamento. A API vê o proxy como o par da conexão.
Esse fluxo não serve para testar o IP do cliente ou a persistência da conexão.
Não segue redirecionamentos nem repete
requisições, e encerra as conexões nos dois lados após cada resposta. O proxy
usa 1 segundo para conectar e 5 segundos de
inatividade na espera pelo servidor, aceita até 32 conexões simultâneas
e mantém o log de acesso desabilitado.

A CLI verifica as proteções em execução e espera um HTTP 200 da API em
até 15 segundos a partir do início do contêiner da API. Cada sondagem é
cancelada após no máximo 1 segundo, limitado ao tempo restante da janela.
Esse prazo é independente do timeout por operação HTTPX do `check`.
Cada contêiner tem um watchdog de 120 segundos a partir do próprio início. O proxy
conserva a rota de entrada necessária à publicação Docker. O
encaminhamento IP fica desabilitado no namespace do proxy, que não oferece
um listener na rede isolada da API. Cada execução remove apenas seus
contêineres e redes e mantém as imagens construídas. O encerramento
abrupto do processo ou do Engine pode deixar
contêineres parados e redes. Localize-os com
`docker ps -a --filter label=org.trialchimp.demo.run` e
`docker network ls --filter label=org.trialchimp.demo.run`. Confirme o
rótulo e o encerramento da sessão antes de remover os contêineres e
depois as redes dessa sessão pelos IDs.

A construção usa a configuração de credenciais existente do Docker. No
Windows, o TrialChimp procura `docker-credential-desktop.exe` no `PATH`
do terminal e, se necessário, nos diretórios padrão de instalação do
Docker Desktop. O diretório encontrado é adicionado apenas ao processo
da construção. Se o helper configurado continuar indisponível, execute
novamente em um terminal onde sua conta Docker tenha acesso a ele.

O fluxo direto com `check --url` continua disponível e não usa Docker.

## Testes

Instale o Pytest e o SDK Docker para coletar a suíte de desenvolvimento.
Os testes unitários simulam operações Docker e dispensam um Engine em execução.

```bash
python -m pip install -e ".[dev,docker]"
python -m pip check
python -m pytest -q -m "not http_integration and not docker_e2e"
python -m pip install -r examples/demo_api/requirements.txt
python -m pytest -q -m http_integration
```

Os testes unitários usam transporte HTTP controlado. Os testes de integração
iniciam serviços locais em loopback e dispensam serviços externos.
Para incluir os testes de aceitação Docker, construa primeiro as duas
imagens e defina `TRIALCHIMP_DOCKER_E2E=1` no processo do Pytest. Uma
execução explicitamente habilitada falha se os pré-requisitos estiverem ausentes.
O controle de isolamento do host usa `host.docker.internal` do Docker
Desktop. O host de testes precisa de um IPv4 fora do loopback para
verificar que a porta publicada está inacessível por esse endereço.
Execute `python -m pytest -q -m docker_e2e` com a variável definida para
selecionar somente os testes Docker E2E. O GitHub Actions roda os testes
unitários e de integração HTTP no Windows e no Linux. As verificações de
isolamento do Docker Desktop rodam separadamente no ambiente de aceitação local.

### Atualização das imagens de aceitação

Resolva o `requirements.txt` em um ambiente limpo Linux com CPython 3.13
compatível com a base fixada. Na pasta da demonstração, use
`python -m pip install --dry-run --ignore-installed --only-binary=:all: --report resolved.json -r requirements.txt`
para revisar as versões resolvidas e os hashes das wheels. Atualize o lock
com versões exatas e hashes verificados para as arquiteturas pretendidas.
Para atualizar as bases, verifique a versão e o digest publicados de cada
imagem oficial antes de editar o Dockerfile correspondente.

Quando os arquivos da demonstração mudarem, execute a partir da raiz do
repositório e atualize `DEMO_DIGEST` com o digest revisado. O contexto
do proxy tem seu digest calculado automaticamente.

```bash
python -c "from pathlib import Path; from trialchimp.docker_environment import DEMO_FILES, build_context; context, digest = build_context(Path('examples/demo_api'), DEMO_FILES); context.close(); print(digest)"
```

Reconstrua as duas imagens e execute a aceitação Docker. A saída da suíte
registra os IDs das imagens e as versões instaladas na API. Guarde os
valores com as evidências de aceitação.

## Roadmap

- [x] Ambiente de demonstração com FastAPI
- [x] Orquestração Docker da demonstração
- [x] Descoberta de endpoints via OpenAPI
- [ ] Motor de testes HTTP de contrato e fumaça
- [ ] Relatórios e evidências de testes
- [ ] Análise de confiabilidade

## Tecnologias

Python · Argparse · HTTPX · FastAPI · Uvicorn · Pytest · Setuptools · Git

---

TrialChimp — Criado para testar. Projetado para garantir
confiabilidade.
