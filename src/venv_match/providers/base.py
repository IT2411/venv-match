"""Abstract Environment Provider protocol and shared models for polyglot environments."""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from venv_match.schema import EXTENSION_NAMESPACE_RE


@dataclass(frozen=True)
class ProviderDetection:
    """Result of probing whether an ecosystem environment exists in a workspace."""

    ecosystem: str
    display_name: str
    detected: bool
    root_path: Path
    runtime_manager: str | None = None
    env_path: Path | None = None
    markers_found: tuple[str, ...] = ()
    details: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ecosystem": self.ecosystem,
            "display_name": self.display_name,
            "detected": self.detected,
            "root_path": str(self.root_path),
            "runtime_manager": self.runtime_manager,
            "env_path": str(self.env_path) if self.env_path is not None else None,
            "markers_found": list(self.markers_found),
            "details": dict(self.details) if self.details is not None else {},
        }


@dataclass(frozen=True)
class ProviderSnapshot:
    """Normalized, deterministic snapshot captured by an EnvProvider."""

    ecosystem: str
    schema_version: str
    runtime: dict[str, Any]
    packages: dict[str, str]
    metadata: dict[str, Any]
    errors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not EXTENSION_NAMESPACE_RE.match(self.ecosystem):
            raise ValueError(
                f"Invalid provider ecosystem slug '{self.ecosystem}'. "
                "Must match '^[a-z][a-z0-9_]{1,63}$'."
            )

    def to_extension_payload(self) -> dict[str, Any]:
        """Convert into a deterministic Schema 1.1 extension dictionary."""
        return {
            "schema_version": self.schema_version,
            "runtime": dict(sorted(self.runtime.items())),
            "packages": dict(sorted(self.packages.items())),
            "metadata": dict(sorted(self.metadata.items())),
            "errors": list(self.errors),
        }


@runtime_checkable
class EnvProvider(Protocol):
    """Protocol implemented by every built-in or external ecosystem environment provider."""

    ecosystem: str
    display_name: str

    def detect(self, workspace_path: Path) -> ProviderDetection:
        """Return whether this ecosystem is present in workspace_path (read-only)."""
        ...

    def capture(
        self,
        workspace_path: Path,
        *,
        timeout_seconds: float = 15.0,
    ) -> ProviderSnapshot:
        """Capture deterministic runtime and dependency metadata for this ecosystem."""
        ...


def find_executable(names: tuple[str, ...]) -> str | None:
    """Return the first executable found on PATH from candidate command names."""
    for name in names:
        found = shutil.which(name)
        if found is not None:
            return found
    return None


def run_probe_command(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    timeout_seconds: float = 15.0,
) -> tuple[bool, str, str]:
    """Execute a safe read-only CLI probe (shell=False) returning (ok, stdout, stderr)."""
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_seconds,
        )
        return (
            proc.returncode == 0,
            (proc.stdout or "").strip(),
            (proc.stderr or "").strip(),
        )
    except subprocess.TimeoutExpired:
        return False, "", f"Command timed out after {timeout_seconds}s: {cmd[0]}"
    except OSError as exc:
        return False, "", str(exc)
