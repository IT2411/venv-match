"""Configuration objects for environment snapshot collection."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from venv_match.collectors.environment import validate_env_var_name
from venv_match.schema import validate_extensions_dict


@dataclass(frozen=True)
class CaptureConfig:
    """Configuration controlling which environment sections and variables are captured."""

    include_packages: bool = True
    include_platform: bool = True
    include_runtime: bool = True
    env_vars: tuple[str, ...] = ()
    include_env_values: bool = False
    strict_optional_collectors: bool = False
    target_env: Path | str | None = None
    python_executable: Path | str | None = None
    probe_timeout_seconds: float = 30.0
    extensions: Mapping[str, Mapping[str, Any]] | None = None

    def __post_init__(self) -> None:
        if self.target_env is not None and self.python_executable is not None:
            raise ValueError(
                "CaptureConfig cannot specify both 'target_env' and 'python_executable'."
            )
        if self.probe_timeout_seconds <= 0:
            raise ValueError("'probe_timeout_seconds' must be a positive number.")

        normalized_vars = tuple(
            sorted({validate_env_var_name(name) for name in self.env_vars})
        )
        object.__setattr__(self, "env_vars", normalized_vars)

        if self.extensions is not None:
            validated_ext = validate_extensions_dict(self.extensions)
            object.__setattr__(self, "extensions", validated_ext)
