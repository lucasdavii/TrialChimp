# Privacidade e tratamento de dados

[Início](../README.pt-BR.md) · [English](privacy.md) · [Relatórios](reports.pt-BR.md)

## Requisições e saída no terminal

- `check` consulta a URL informada. `scan` obtém o documento OpenAPI e lista operações sem executá-las. As requisições de teste vão para a API selecionada e podem incluir caminhos, parâmetros, cabeçalhos permitidos e, no POST controlado em Docker, um corpo JSON sintético. O serviço que recebe esses dados pode registrá-los.
- O cliente HTTP direto verifica TLS, ignora as configurações de proxy do ambiente e não segue redirecionamentos. URLs com credenciais embutidas são rejeitadas. Os diagnósticos omitem URLs de destino e payloads brutos. A descoberta ainda exibe modelos de rota, nomes de parâmetros e descrições disponíveis. A ocultação nas descrições é limitada aos padrões reconhecidos. Prévias e resultados de suítes podem exibir IDs definidos pelo usuário, modelos de rota ou metadados de verificação. Use nomes e dados sintéticos e mantenha segredos fora de comandos, contratos e suítes. O histórico do shell e as capturas do terminal são gerenciados fora do TrialChimp.
- As sugestões usam o arquivo OpenAPI JSON local selecionado. A compilação de contratos não busca referências externas. A construção das imagens pode baixar imagens e wheels e usa a configuração de credenciais existente no Docker. A demo isolada é executada separadamente da construção.

## Arquivos e retenção

A autenticação de consultas e testes HTTPS diretos solicita a credencial sem
eco. O TrialChimp mantém a credencial na memória do processo durante a execução.
Ela não é persistida nem passada à demo ou à descoberta. Apenas a origem HTTPS
selecionada recebe o cabeçalho de autenticação. O valor e o cabeçalho ficam fora
do modelo de resultados e dos relatórios.

- Os relatórios são gerados localmente mediante solicitação, em JSON, HTML, CSV ou PDF. HTML e PDF podem ser consultados offline, e os renderizadores não buscam recursos externos. Os relatórios usam a posição dos casos e omitem IDs personalizados, URLs brutas, valores de query, cabeçalhos e corpos. Eles ainda podem conter horários, status, diagnósticos, versão do software e a impressão digital do arquivo OpenAPI. Revise o artefato antes de compartilhá-lo.
- Os relatórios exigem um caminho novo em um sistema de arquivos local com suporte a links físicos. A exportação prepara o arquivo completo antes de publicá-lo. Arquivos existentes são preservados. Modelos de suíte e sugestões exportadas são arquivos locais separados. Suítes personalizadas podem conter os dados e as expectativas que você inserir.
- Não há histórico persistente de execuções ou política automática de retenção para relatórios e suítes. O TrialChimp processa os resultados da execução atual. Os arquivos salvos permanecem sob seu controle. Os cadastros da demo ficam na memória do processo durante uma sessão. Uma interrupção abrupta do host ou do Engine pode deixar recursos Docker, e as imagens construídas são preservadas. Consulte [limpeza e limitações do Docker](docker-and-validation.pt-BR.md#demonstração-em-docker).
