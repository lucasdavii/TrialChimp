
from argparse import Namespace

import pytest

from trialchimp.cli import check, scan


# Verifica as mensagens produzidas pela função de descoberta de endpoints.
def test_scan(capsys):
    # Arrange — prepara os argumentos necessários para o teste.
    args = Namespace(
        url="http://localhost:8000",
        timeout=30,
    )

    # Act — executa a função e recupera as saídas capturadas.
    scan(args)
    captured = capsys.readouterr()

    # Assert — verifica se as mensagens correspondem ao resultado esperado.
    assert "Starting API discovery..." in captured.out
    assert "Target: http://localhost:8000" in captured.out
    assert "Timeout: 30s" in captured.out


# Parametriza o teste para executá-lo com diferentes valores de timeout.
# Cada valor da lista gera uma execução independente.
@pytest.mark.parametrize("timeout", [30, 40, 60])
def test_check(timeout, capsys):
    # Arrange — prepara os argumentos utilizando o timeout parametrizado.
    args = Namespace(
        url="http://localhost:8000",
        timeout=timeout,
    )

    # Act — executa a verificação e recupera as saídas capturadas.
    check(args)
    captured = capsys.readouterr()

    # Assert — verifica as mensagens produzidas pela função.
    assert "Starting API availability check..." in captured.out
    assert "Target: http://localhost:8000" in captured.out

    # Verifica se a função respeita o timeout recebido em cada execução.
    assert f"Timeout: {timeout}s" in captured.out
