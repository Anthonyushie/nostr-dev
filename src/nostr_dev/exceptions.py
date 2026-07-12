"""Application-specific exceptions with CLI-safe messages."""


class NostrDevError(Exception):
    """Base exception for nostr-dev errors."""

    default_message = "An unexpected nostr-dev error occurred."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.default_message
        super().__init__(self.message)


class RelayConnectionError(NostrDevError):
    """Raised when a relay cannot be reached."""

    default_message = "Unable to connect to the relay."


class RelayTimeoutError(NostrDevError):
    """Raised when a relay operation times out."""

    default_message = "The relay request timed out."


class GitHubAPIError(NostrDevError):
    """Raised when the GitHub API returns an error."""

    default_message = "The GitHub API request failed."


class GitHubRateLimitError(GitHubAPIError):
    """Raised when GitHub API rate limits are exhausted."""

    default_message = "GitHub API rate limit exceeded."


class SecretStoreError(NostrDevError):
    """Raised when secret storage fails."""

    default_message = "Unable to access the secret store."


class ConfigError(NostrDevError):
    """Raised when configuration cannot be loaded or saved."""

    default_message = "Unable to load or save configuration."
