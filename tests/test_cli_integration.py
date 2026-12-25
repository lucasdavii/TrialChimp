import subprocess
import sys

import pytest


def test_cli_version():
    result = subprocess.run(
        [sys.executable, "-m", "trialchimp", "--version"],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 0
    assert "TrialChimp" in result.stdout
    assert result.stderr == ""

def test_cli_default_timeout():
    result = subprocess.run(
    [sys.executable, "-m", "trialchimp", "check", "--url", "http://localhost:8000"],
    capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert "Timeout: 30s" in result.stdout
    assert result.stderr == ""

def test_cli_missing_url():
    result = subprocess.run(
        [sys.executable, "-m", "trialchimp", "check"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "error: the following arguments are required: --url" in result.stderr
    assert result.stdout == ""



@pytest.mark.parametrize("timeout", [15, 45,  120])
def test_cli_custom_timeout(timeout):
    result = subprocess.run(
        [sys.executable, "-m", "trialchimp", "check", "--url", "http://localhost:8000", "--timeout", str(timeout)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert f"Timeout: {timeout}s" in result.stdout
    assert result.stderr == ""

@pytest.mark.parametrize("timeout", ["abc", "1.5", "banana"])
def test_cli_invalid_timeout(timeout):
    result = subprocess.run(
        [sys.executable, "-m", "trialchimp", "check", "--url", "http://localhost:8000", "--timeout", timeout],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "invalid int value" in result.stderr
    assert result.stdout == ""
