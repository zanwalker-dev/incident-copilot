import socket

import pytest
from pytest_socket import SocketBlockedError
from typer.testing import CliRunner

from incident_copilot import __version__
from incident_copilot.cli import app


def test_version_flag_prints_version() -> None:
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


@pytest.mark.filterwarnings("ignore:A test tried to use socket")
def test_network_is_blocked_in_tests() -> None:
    with pytest.raises(SocketBlockedError):
        socket.create_connection(("1.1.1.1", 443), timeout=1)
