"""Typed exceptions shared by the domain and its adapters."""

from __future__ import annotations


class DarijaDeskError(Exception):
    """Base class for every error raised by this project."""


class ConfigurationError(DarijaDeskError):
    """The runtime configuration is unusable."""


class StorageError(DarijaDeskError):
    """The database could not complete an operation."""


class DatabaseLockedError(StorageError):
    """SQLite stayed locked after the retry window."""


class InputRejectedError(DarijaDeskError):
    """User input failed the input guard."""


class NotFoundError(DarijaDeskError):
    """The requested object does not exist."""


class NotAuthorizedError(DarijaDeskError):
    """The session may not access the requested object."""


class SessionLockedError(DarijaDeskError):
    """Verification is locked for this session."""


class RateLimitedError(DarijaDeskError):
    """The session exceeded its message allowance."""


class BudgetExceededError(DarijaDeskError):
    """A token or spend budget was exhausted."""


class GuardrailViolation(DarijaDeskError):
    """Output or input violated a guardrail rule."""


class ToolExecutionError(DarijaDeskError):
    """A tool could not complete its work."""


class PackValidationError(DarijaDeskError):
    """A shop pack failed validation and was not imported."""

    def __init__(self, issues: list[str]) -> None:
        super().__init__("shop pack validation failed")
        self.issues = issues


class ToolInputError(ToolExecutionError):
    """Tool arguments failed validation."""


class LLMError(DarijaDeskError):
    """Base class for model provider failures."""


class LLMTimeoutError(LLMError):
    """The provider did not answer in time."""


class LLMRateLimitError(LLMError):
    """The provider asked us to slow down."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class LLMServerError(LLMError):
    """The provider returned a server error."""


class LLMResponseError(LLMError):
    """The provider returned a response we cannot use."""


class CircuitOpenError(LLMError):
    """The circuit breaker is open; calls fail fast."""


class ReplayCacheMiss(LLMError):
    """A replay-mode call has no recorded response."""
