"""Typed exception hierarchy for Venv Match with machine-readable codes and details."""

from typing import Any


class VenvMatchError(Exception):
    """Base exception for all Venv Match errors."""

    default_code: str = "VM_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message: str = message
        self.code: str = code if code is not None else self.default_code
        self.details: dict[str, Any] = dict(details) if details is not None else {}

    def to_dict(self) -> dict[str, Any]:
        """Serialize exception metadata into a JSON-compatible dictionary."""
        return {
            "code": self.code,
            "error_type": type(self).__name__,
            "message": self.message,
            "details": dict(self.details),
        }


class SnapshotError(VenvMatchError):
    """Base error for snapshot loading, parsing, or schema validation failures."""

    default_code = "VM_SNAPSHOT_ERROR"


# Backwards-compatible alias preserved from v0.1.0–v0.2.1
SnapshotFormatError = SnapshotError


class SnapshotSizeLimitError(SnapshotError):
    """Raised when a snapshot or plan input exceeds MAX_SNAPSHOT_BYTES."""

    default_code = "VM_SNAPSHOT_SIZE_LIMIT"


class SchemaVersionError(SnapshotError):
    """Raised when a snapshot uses an unsupported schema_version."""

    default_code = "VM_UNSUPPORTED_SCHEMA_VERSION"


# Backwards-compatible alias preserved from v0.1.0–v0.2.1
UnsupportedSchemaVersionError = SchemaVersionError


class CollectionError(VenvMatchError):
    """Raised when a required environment collection or filesystem I/O operation fails."""

    default_code = "VM_COLLECTION_ERROR"


class ComparisonError(VenvMatchError):
    """Raised when snapshots cannot be compared or comparison options are invalid."""

    default_code = "VM_COMPARISON_ERROR"


class EnvironmentNotFoundError(CollectionError):
    """Raised when a target virtual environment or its Python executable cannot be found."""

    default_code = "VM_ENV_NOT_FOUND"


class RuntimeNotFoundError(CollectionError):
    """Raised when a requested runtime tool or installer backend (e.g. uv) is unavailable."""

    default_code = "VM_RUNTIME_NOT_FOUND"


class InvalidPackageSpecError(SnapshotError):
    """Raised when a package specifier or constraint is malformed or unsafe."""

    default_code = "VM_INVALID_PACKAGE_SPEC"


class InvalidIndexUrlError(VenvMatchError):
    """Raised when a wheel index URL or find-links entry violates security policy."""

    default_code = "VM_INVALID_INDEX_URL"


class InvalidIgnorePathError(ComparisonError):
    """Raised when a comparison --ignore path does not reference a valid section/extension."""

    default_code = "VM_INVALID_IGNORE_PATH"


class VenvCreationError(CollectionError):
    """Raised when creating a virtual environment fails."""

    default_code = "VM_VENV_CREATION_FAILED"


class DependencyInstallError(CollectionError):
    """Raised when installing dependencies into a virtual environment fails."""

    default_code = "VM_DEPENDENCY_INSTALL_FAILED"


class EnvironmentValidationError(VenvMatchError):
    """Raised when environment validation encounters an invalid validation configuration."""

    default_code = "VM_ENV_VALIDATION_ERROR"


class SubprocessTimeoutError(CollectionError):
    """Raised when an external probe, venv creation, or installer subprocess times out."""

    default_code = "VM_SUBPROCESS_TIMEOUT"


class MissingExtraError(VenvMatchError):
    """Raised when a feature requiring an optional extra (e.g. venv-match[project]) is called."""

    default_code = "VM_MISSING_EXTRA"
