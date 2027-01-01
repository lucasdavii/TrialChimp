# Docker e validação

[Início](../README.pt-BR.md) · [English](docker-and-validation.md) · [Guia da CLI](cli.pt-BR.md)

Execute os comandos na raiz do repositório, salvo quando o passo indicar outro diretório.

## Demonstração em Docker

Instale o extra Docker e use um Docker Engine Linux local **28.0.0 ou
superior**, com cgroup v2 e seccomp padrão. O Engine precisa informar uma
versão estável. No Windows, o TrialChimp usa o endpoint Linux local do
Docker Desktop. A aceitação foi validada no Windows x86-64 com Docker
Desktop e Engine 29.10.2. Outras plataformas ficam fora do ambiente validado.

A base oficial do HAProxy está fixada em `3.2.31-trixie` por digest. Reconstrua
as imagens confiáveis antes de usar a demonstração local. Este fluxo é
inadequado para produção.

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

Os dois contêineres rodam sem root, com todas as capabilities removidas,
`no-new-privileges`, seccomp padrão e filesystem raiz somente leitura.
Não há bind mounts do host nem socket Docker, e o `/tmp` usa tmpfs de 16 MiB.
A API tem limite de 0,5 CPU, 256 MiB de RAM e 64 PIDs. O HAProxy tem limite
de 0,25 CPU, 64 MiB e 16 PIDs. Nenhum deles tem swap adicional.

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

## Aceitação da v0.2

Depois de instalar as dependências de desenvolvimento e da demo, rode a suíte
completa no PowerShell do Windows com o Engine Linux ativo:

```powershell
docker version --format '{{.Server.Os}} {{.Server.Version}}'
if ($LASTEXITCODE -ne 0) { throw 'Docker Engine unavailable.' }
python -m trialchimp build-demo --project examples/demo_api
if ($LASTEXITCODE -ne 0) { throw 'Demo image build failed.' }
$env:TRIALCHIMP_DOCKER_E2E = '1'
try {
    python -m pytest -q -rs
} finally {
    Remove-Item Env:TRIALCHIMP_DOCKER_E2E
}
```

- O proprietário executou a suíte completa no Windows x86-64 com Docker
  Desktop e Engine Linux 29.10.2 no commit
  `7fc3ae6fb0bd0c0271cffb833e7bcd9a8918e28d`. **368 testes passaram em 229,22 s**,
  incluindo os **12 Docker E2E**. Um teste de pseudoterminal POSIX foi pulado
  no Windows. Nenhum contêiner ou rede de sessão do TrialChimp permaneceu.
- O GitHub Actions aprovou os testes unitários e de integração CLI/HTTP
  no Windows e no Linux nesse commit. [Execução da CI](https://github.com/lucasdavii/TrialChimp/actions/runs/53089113185)
- A versão mínima do Engine é um pré-requisito. A evidência de aceitação
  Docker vale para o ambiente acima e para o HAProxy 3.2.29 fixado anteriormente.
  A atualização descrita abaixo vale para a árvore em desenvolvimento. Os formatos
  de relatório foram verificados por testes automatizados, e os PDFs foram
  revisados visualmente em tela. Importação nativa no Excel e no LibreOffice
  e impressão física continuam sem validação.

## Atualização de segurança do HAProxy

O [Dockerfile do proxy](../src/trialchimp/proxy/Dockerfile) fixa a imagem oficial
`3.2.31-trixie` no índice
`sha256:8c2b495613c8d6181021046ed1d4601f1b0639706d83fbe3d90d77cac09ddd6a`.
O manifesto `linux/amd64` é
`sha256:bee56650fc47aeaac2b06fca04efb31ed5ee76f67e0239f8751a8aa7e773d52c`.
O [boletim do fornecedor](https://cdn.haproxy.com/blog/december-2026-cve-security-bulletin-2)
indica a 3.2.31 como corrigida para CVE-2026-158615 e a 3.2.30 como corrigida
para os problemas de QUIC do boletim. HTTP/2 e QUIC continuam fora do fluxo
suportado pelo proxy. A atualização atende às versões indicadas nesse boletim.
A aceitação funcional não comprova ausência de vulnerabilidades na imagem ou
nas suas dependências. Acompanhe os riscos residuais em
[Componentes de terceiros](../THIRD_PARTY.md).

A imagem atualizada passou nos 12 Docker E2E em Windows x86-64 com Docker
Desktop e Engine Linux 29.10.2. O proxy em execução informou
`3.2.31-75b34d3`. Os testes verificaram publicação apenas em loopback,
proteções em execução, comportamento HTTP e limpeza das sessões. Nenhum
contêiner ou rede de sessão do TrialChimp permaneceu após a execução.
