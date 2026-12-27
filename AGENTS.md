# TrialChimp — Diretrizes de desenvolvimento

## Identidade e escopo

- O TrialChimp é um produto de engenharia de testes e confiabilidade de APIs. Preserve a especificação vigente v1.1 e o roadmap incremental.
- Desenvolva de dentro para fora. Valide o núcleo Python independente pela CLI antes de evoluir a interface. A Sessão 01 foi concluída pedagogicamente e a v0.1 segue em desenvolvimento.
- Trabalhe dentro dos requisitos da entrega. Não invente funcionalidades nem antecipe itens de versões futuras sem autorização.
- Mantenha as alterações nos arquivos relacionados à entrega. Justifique refatorações extensas e só remova código ou documentação quando houver necessidade comprovada. Obtenha aprovação para mudanças arquiteturais significativas.

## Metodologia e fluxo

Use IA intensivamente na implementação e acompanhe o produto por entregas verificáveis. Conforme a D-010, a formação profissional segue em paralelo. Evite transformar cada implementação em aula ou exigir domínio prévio das bibliotecas. Mantenha revisão técnica, atenção à segurança e responsabilidade pelas entregas.

1. Consulte os requisitos e a documentação relevante.
2. Inspecione o código e o estado do Git.
3. Defina o plano e os critérios de aceitação verificáveis.
4. Implemente com apoio de IA e revise as decisões críticas de segurança, confiabilidade e arquitetura.
5. Execute os testes e corrija os defeitos encontrados.
6. Revise o diff e verifique possíveis regressões.
7. Apresente as evidências de aceitação, os resultados e as limitações.
8. Submeta a entrega à revisão e à aprovação do proprietário. Após aprovação, documente e versione conforme a autorização recebida. A publicação cabe ao proprietário.

## Qualidade de código

- Separe responsabilidades e evite complexidade e abstrações prematuras.
- Use identificadores e mensagens da aplicação em inglês. Escreva comentários explicativos em português quando necessários e evite repetir o que o código já expressa.
- Justifique cada dependência. Introduza frameworks somente quando houver necessidade técnica. Preserve a compatibilidade com os requisitos declarados no projeto.

## Engenharia de testes

- Implemente testes proporcionais aos requisitos e aos riscos. Considere cenários positivos, negativos, valores de fronteira e regressões.
- Distinga testes unitários, de integração e de ponta a ponta. Preserve a capacidade dos testes de revelar defeitos e não os altere para mascarar falhas.
- Declare aprovação somente para testes executados. Informe os resultados reais e as limitações, inclusive verificações que ficaram pendentes.

## Segurança

- Aplique os requisitos de segurança da especificação desde a primeira execução em Docker. Trate o isolamento em Docker como uma camada de proteção.
- Não execute código desconhecido diretamente no processo principal nem exponha o socket do Docker aos contêineres analisados.
- Restrinja privilégios, recursos, rede e acesso a arquivos conforme os requisitos. Mantenha credenciais, tokens e segredos fora do código e dos logs.

## Git

- Verifique o estado do Git antes de editar e preserve as alterações do usuário.
- Faça push somente com autorização explícita.
- Execute comandos destrutivos somente com aprovação específica.

### Autoria e identidade no Git

- Preserve a identidade Git configurada pelo proprietário. Não altere `user.name` ou `user.email` e não configure Codex, ChatGPT ou qualquer ferramenta de IA como autor ou committer.
- Faça commits somente com autorização explícita. Antes de cada commit, verifique a identidade configurada. Se estiver ausente ou incorreta, informe o proprietário antes de prosseguir.
- Use mensagens profissionais, concisas e descritivas, seguindo Conventional Commits.
- Não adicione automaticamente trailers `Co-authored-by` referentes à IA. Não inclua assinaturas, créditos promocionais ou referências desnecessárias à ferramenta nos commits.
- Respeite as exigências de atribuição, licenciamento e transparência aplicáveis ao código utilizado.

## Integração com o LC Mind

- Use o vault LC Mind como fonte estratégica e técnica. Respeite o `AGENTS.md` na raiz do vault e consulte as notas relevantes antes de decisões importantes.
- Em `02 — Projetos/TrialChimp/`, consulte as notas `TrialChimp — Visão Geral`, `TrialChimp — Especificação do Produto`, `TrialChimp — Roadmap`, `TrialChimp — Arquitetura`, `TrialChimp — Decisões Técnicas` (D-007 e D-010), `TrialChimp — Requisitos Não Funcionais` e `TrialChimp — Sessão 01 — Fundação técnica`. Em `03 — Aprendizado/`, consulte `Metodologia de formação profissional`.
- Use caminhos relativos à raiz do vault como referência e mantenha a especificação completa na fonte. Se houver divergência entre documentos, informe-a explicitamente.
- Modifique o LC Mind somente com autorização. Se o vault ou uma nota estiver inacessível, informe a limitação sem presumir seu conteúdo.
