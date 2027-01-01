# TrialChimp

<img src="src/trialchimp/assets/trialchimp-128.png" alt="Símbolo do TrialChimp" width="96">

[English](README.md) | **Português (Brasil)**

TrialChimp é uma CLI em Python para testes de APIs. Verifique a disponibilidade HTTP, descubra operações pelo OpenAPI, execute suítes e exporte evidências para revisão.

## O que você pode fazer

- Verificar o status HTTP e descobrir endpoints e parâmetros a partir de OpenAPI em JSON.
- Executar testes de fumaça e de contrato de resposta com GET e HEAD, criar suítes reutilizáveis e revisar sugestões determinísticas do OpenAPI antes de executá-las.
- Escolher como prosseguir após uma falha e preservar resultados parciais quando uma execução é interrompida.
- Exportar relatórios resumidos ou técnicos em JSON, HTML offline, CSV ou PDF.
- Usar a demonstração FastAPI confiável em Docker para cenários POST controlados.

## Início rápido

A partir de um checkout Git, use Python 3.13 ou superior. No PowerShell, crie e ative um ambiente virtual.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

No Linux, use `python -m venv .venv` e `source .venv/bin/activate`. Execute os comandos abaixo na raiz do repositório, com o ambiente virtual ativo. Este exemplo usa a demo local sem Docker.

```console
python -m pip install -e .
python -m pip install -r examples/demo_api/requirements.txt
python -m uvicorn --app-dir examples/demo_api app:app --host 127.0.0.1 --port 8000 --no-access-log
```

Em outro terminal, ative o mesmo ambiente e execute:

```console
python -m trialchimp check --url http://127.0.0.1:8000/health
python -m trialchimp scan --url http://127.0.0.1:8000/openapi.json
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --report results.html
```

`check` informa o status, `scan` lista operações sem executá-las e `test` executa o caso selecionado. Use um caminho novo para o relatório. Execute `python -m trialchimp --help` para explorar a CLI.

## Documentação

- [Guia da CLI](docs/cli.pt-BR.md) · limites do OpenAPI, contratos, suítes, sugestões e códigos de saída
- [Relatórios](docs/reports.pt-BR.md) · perfis, importação CSV e dependência opcional de PDF
- [Docker e validação](docs/docker-and-validation.pt-BR.md) · configuração, isolamento, comandos de teste e evidências de aceitação
- [Privacidade e tratamento de dados](docs/privacy.pt-BR.md) · o que é enviado, exibido e armazenado

## Estado do projeto

O TrialChimp v0.2 é um projeto experimental de portfólio para aprendizado e testes locais. Seu uso em produção é inadequado. A atualização de segurança do HAProxy permanece pendente. Consulte os [ambientes validados e suas limitações](docs/docker-and-validation.pt-BR.md#aceitação-da-v02). O TrialChimp ainda não adota uma licença de código aberto. Os [componentes de terceiros](THIRD_PARTY.md) mantêm os termos de suas respectivas licenças.
