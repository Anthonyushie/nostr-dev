import pytest

from nostr_dev.exceptions import (
    ConfigError,
    GitHubAPIError,
    GitHubRateLimitError,
    NostrDevError,
    RelayConnectionError,
    RelayTimeoutError,
    SecretStoreError,
)


@pytest.mark.parametrize(
    "error_type",
    [
        NostrDevError,
        RelayConnectionError,
        RelayTimeoutError,
        GitHubAPIError,
        GitHubRateLimitError,
        SecretStoreError,
        ConfigError,
    ],
)
def test_exceptions_use_cli_safe_messages(error_type: type[NostrDevError]) -> None:
    error = error_type("A direct CLI message.")

    assert str(error) == "A direct CLI message."
    assert error.message == "A direct CLI message."


def test_exceptions_have_default_messages() -> None:
    assert str(RelayTimeoutError())
    assert str(SecretStoreError())
