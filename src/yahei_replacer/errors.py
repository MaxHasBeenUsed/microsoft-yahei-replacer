"""Exception hierarchy carrying CLI exit codes."""

from __future__ import annotations

from yahei_replacer.constants import EXIT_ERROR, EXIT_WARN_OR_DRIFT


class YaheiReplacerError(Exception):
    """Base error for all expected CLI failures."""

    exit_code: int = EXIT_ERROR


class HardBlockError(YaheiReplacerError):
    """Non-overridable validation failure in the font pipeline."""

    exit_code: int = EXIT_ERROR


class SoftBlockError(YaheiReplacerError):
    """Validation failure overridable via --force."""

    exit_code: int = EXIT_WARN_OR_DRIFT


class PrivilegeError(YaheiReplacerError):
    """Command requires Administrator privileges."""

    exit_code: int = EXIT_ERROR


class StateCorruptionError(YaheiReplacerError):
    """Deployment Manifest or State Directory artifacts are corrupt or tampered."""

    exit_code: int = EXIT_ERROR


class PendingRebootError(YaheiReplacerError):
    """Refusing to stack operations inside an active Pending Reboot Window."""

    exit_code: int = EXIT_WARN_OR_DRIFT


class BundleVerificationError(YaheiReplacerError):
    """Font Bundle manifest or SHA-256 verification failed."""

    exit_code: int = EXIT_ERROR


class RecipeValidationError(YaheiReplacerError):
    """Build Recipe TOML schema or CLI shortcut validation failed."""

    exit_code: int = EXIT_ERROR
