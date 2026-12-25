[English](README.md) | **Português (Brasil)**# TrialChimp

[English](README.md) | **Português (Brasil)**

**Ferramenta de Testes e Confiabilidade de APIs**

O TrialChimp é um projeto em desenvolvimento, criado para
simplificar testes de APIs, descoberta automatizada de
endpoints e análise de confiabilidade.

## Estado do Desenvolvimento

Etapa de fundação — v0.1.0

Funcionalidades implementadas:

- Interface de linha de comando (CLI) em Python.
- Arquitetura de subcomandos.
- Processamento de argumentos e validação de tipos.
- Consulta da versão instalada.
- Testes unitários e de integração da CLI.
- Instalação editável e dependências de desenvolvimento.

Os comandos de descoberta e disponibilidade atualmente
simulam o comportamento da CLI. Requisições HTTP reais
e integração com Docker estão previstas para etapas futuras.

## Requisitos

- Python 3.13 ou superior
- Git

## Configuração do Ambiente de Desenvolvimento

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

## Utilização da CLI

Exibir os comandos disponíveis:

```bash
python -m trialchimp --help
```

Consultar a versão instalada:

```bash
python -m trialchimp --version
```

Executar o comando de descoberta:

```bash
python -m trialchimp scan --url http://localhost:8000
```

Executar o comando de disponibilidade:

```bash
python -m trialchimp check --url http://localhost:8000 --timeout 30
```

## Testes

```bash
python -m pytest -v
```

A suíte inclui testes unitários, testes de integração da CLI,
cenários parametrizados e validação de argumentos inválidos.

## Roadmap

- [ ] Ambiente de demonstração com FastAPI
- [ ] Orquestração com Docker
- [ ] Descoberta de endpoints via OpenAPI
- [ ] Testes HTTP automatizados
- [ ] Relatórios e evidências de testes
- [ ] Análise de confiabilidade

## Tecnologias

Python · Argparse · Pytest · Setuptools · Git

---

TrialChimp — Criado para testar. Projetado para garantir
confiabilidade.
