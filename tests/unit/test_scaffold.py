from typer.testing import CliRunner

from nostr_dev import __version__
from nostr_dev.cli import app


def test_version_option() -> None:
    result = CliRunner().invoke(app, ["--version"])

    assert result.exit_code == 0
    assert f"nostr-dev {__version__}" in result.stdout
