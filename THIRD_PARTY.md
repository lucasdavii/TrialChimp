# Componentes de terceiros

Este inventário registra as licenças informadas pelos projetos e pelos
metadados das distribuições usadas no ambiente de desenvolvimento e na
imagem de aceitação. As versões da imagem da API constam em
[`requirements.lock`](examples/demo_api/requirements.lock). Uma nova resolução
das faixas do ambiente local pode alterar o conjunto instalado.

## Pacotes Python

| Licença | Componentes |
|---|---|
| MIT | annotated-doc, annotated-types, AnyIO, h11, Iniconfig, pip, Pluggy, Pydantic, pydantic-core, Pytest, typing-inspection, urllib3, charset-normalizer |
| BSD-3-Clause | Click, Colorama, HTTP Core, HTTPX, idna, Starlette, Uvicorn |
| BSD-2-Clause | Pygments |
| Apache-2.0 | Docker SDK for Python, OpenTelemetry API, Requests |
| Apache-2.0 ou BSD-2-Clause | Packaging |
| MPL-2.0 | Certifi |
| PSF-2.0 | typing-extensions |
| PSF, conforme metadados | pywin32. A distribuição inclui avisos por componente. |
| MIT, para o backend de build | Setuptools |
| MIT, para o extra `contract` | jsonschema, attrs, jsonschema-specifications, referencing, rpds-py |
| BSD-3-Clause, para o extra `pdf` | [ReportLab](https://pypi.org/project/reportlab/5.2.0/) 5.2.0. A wheel inclui o texto de licença. |
| MIT-CMU, dependência transitiva do extra `pdf` | [Pillow](https://pypi.org/project/Pillow/) 13.0.0 no ambiente verificado. Consulte os avisos de componentes incluídos na wheel. |
| BSD-3-Clause, para os testes de PDF | [pypdf](https://pypi.org/project/pypdf/) ≥7.2.0 e <8. O mínimo inclui as correções da [CVE-2026-150312](https://github.com/advisories/GHSA-vxwm-8m4v-3m2w) e da [CVE-2026-119203](https://github.com/advisories/GHSA-5849-834g-hvw5). |

O extra `pdf` também usa charset-normalizer, listado na tabela. O renderizador
usa o PNG do produto já empacotado e as fontes PDF padrão, sem redistribuir
arquivos de fonte adicionais.

O aviso [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
afeta Pillow 13.0.0 e não informava versão corrigida na revisão. A geração de
PDF carrega apenas o PNG oficial empacotado e não usa a API `ImageMath` nem
aceita imagens fornecidas pelo usuário. O aviso permanece aberto para
acompanhamento. O `pypdf` é usado no ambiente de desenvolvimento para inspecionar
PDFs produzidos pelo projeto.

## Bases Docker

| Componente | Licença e escopo |
|---|---|
| [Imagem oficial Python](https://hub.docker.com/_/python) | O [CPython](https://docs.python.org/3/license.html) segue os termos da Python Software Foundation e inclui avisos adicionais. |
| [Imagem oficial HAProxy](https://hub.docker.com/_/haproxy) | A base `3.2.31-trixie` é fixada pelo digest do índice no [Dockerfile](src/trialchimp/proxy/Dockerfile). O [HAProxy Community Edition](https://docs.haproxy.org/3.2/intro.html) é distribuído sob GPL v2, com avisos próprios para componentes incorporados. |
| [Debian](https://www.debian.org/legal/licenses/) | Os pacotes das bases Bookworm e Trixie têm licenças individuais. Consulte os avisos em `/usr/share/doc/<pacote>/copyright` na imagem correspondente. |

A análise com Docker Scout da base oficial HAProxy `linux/amd64` reportou
dois avisos críticos e um alto no pacote de origem Perl
`5.40.1-6+deb13u1`. O rastreador Debian marca Trixie como vulnerável para
[CVE-2026-151128](https://security-tracker.debian.org/tracker/CVE-2026-151128),
[CVE-2026-151129](https://security-tracker.debian.org/tracker/CVE-2026-151129)
e [CVE-2026-148636](https://security-tracker.debian.org/tracker/CVE-2026-148636).
Na imagem derivada testada, a inspeção das camadas e do inventário Debian
encontrou `perl-base`, com os módulos `Module::Load` e `CPAN::Meta::YAML`
ausentes. Os caminhos afetados nesses três avisos não se aplicam ao artefato
inspecionado, embora o rastreador continue marcando o pacote-fonte Trixie como
vulnerável. Repita a conferência a cada mudança do digest da base oficial.

O repositório contém as receitas de build e a configuração da demonstração.
Os textos de licença e avisos acompanham as distribuições dos componentes.
Antes de redistribuir imagens ou artefatos que os incorporem, examine as
obrigações aplicáveis aos componentes efetivamente incluídos, inclusive a
preservação de avisos e os requisitos de disponibilização de código-fonte.
Este inventário não estabelece uma licença para o TrialChimp.
