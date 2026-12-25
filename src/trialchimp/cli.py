import argparse
from importlib.metadata import version


# Simula a descoberta de endpoints da API.
def scan(args):
    print("Starting API discovery...")
    print(f"Target: {args.url}")
    print(f"Timeout: {args.timeout}s")


# Simula a verificação de disponibilidade da API.
def check(args):
    print("Starting API availability check...")
    print(f"Target: {args.url}")
    print(f"Timeout: {args.timeout}s")


# Centraliza os argumentos compartilhados entre os subcomandos.
# Evita duplicação de código, aplicando o princípio DRY.
def add_common_arguments(parser):
    # URL obrigatória da API que será analisada.
    parser.add_argument(
        "--url",
        type=str,
        required=True,
        help="Target API URL",
    )

    # Tempo limite opcional, com valor padrão de 30 segundos.
    parser.add_argument(
        "--timeout",
        type=int,
        required=False,
        default=30,
        help="Request timeout in seconds",
    )


# Configura a interface de comandos e direciona a execução.
def main():
    # Cria o interpretador principal de argumentos.
    parser = argparse.ArgumentParser(
        prog="trialchimp",
        description="TrialChimp: API testing and reliability toolkit",
    )

    # Consulta a versão registrada nos metadados do pacote instalado.
    # Evita duplicar a versão definida no pyproject.toml.
    parser.add_argument(
        "--version",
        action="version",
        version=f"TrialChimp {version('trialchimp')}",
        help="Show the current version",
    )

    # Cria o gerenciador de subcomandos.
    # O subcomando escolhido será armazenado em args.command.
    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
    )

    # Configura o subcomando de descoberta de endpoints.
    scan_parser = subparsers.add_parser(
        "scan",
        help="Discover API endpoints",
    )

    # Associa a referência da função scan ao subcomando.
    scan_parser.set_defaults(func=scan)
    add_common_arguments(scan_parser)

    # Configura o subcomando de verificação de disponibilidade.
    check_parser = subparsers.add_parser(
        "check",
        help="Check API availability",
    )

    # Associa a referência da função check ao subcomando.
    check_parser.set_defaults(func=check)
    add_common_arguments(check_parser)

    # Interpreta e valida os argumentos recebidos pelo terminal.
    args = parser.parse_args()

    # Executa a função associada ao subcomando escolhido.
    args.func(args)
