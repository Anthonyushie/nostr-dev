"""Command-line interface for nostr-dev."""

import typer

from nostr_dev import __version__
from nostr_dev.commands.common import handle_command_errors, set_debug_enabled
from nostr_dev.commands.events import events
from nostr_dev.commands.github import github_app
from nostr_dev.commands.keys import import_command, keygen, whoami
from nostr_dev.commands.publish import publish
from nostr_dev.commands.relay import relay_app
from nostr_dev.logging import setup_logging

app = typer.Typer(
    add_completion=False,
    help="Developer tooling for Nostr workflows.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


def version_callback(value: bool) -> None:
    """Print the application version and exit."""
    if value:
        typer.echo(f"nostr-dev {__version__}")
        raise typer.Exit


@app.callback()
@handle_command_errors
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=version_callback,
        help="Show the application version and exit.",
        is_eager=True,
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Show more detailed progress output.",
    ),
    debug: bool = typer.Option(
        False,
        "--debug",
        help="Show debug logs and full tracebacks for unexpected errors.",
    ),
) -> None:
    """Developer tooling for Nostr workflows."""
    set_debug_enabled(debug)
    setup_logging(verbose=verbose, debug=debug)


app.command("keygen")(keygen)
app.command("import")(import_command)
app.command("whoami")(whoami)
app.command("publish")(publish)
app.command("events")(events)
app.add_typer(relay_app, name="relay")
app.add_typer(github_app, name="github")
