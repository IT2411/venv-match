"""Configuration objects for environment snapshot collection."""

from collections.abc import Mapping
from dataclasses import dataclass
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
    extensions: Mapping[str, Mapping[str, Any]] | None = None

    def __post_init__(self) -> None:
        normalized_vars = tuple(
            sorted({validate_env_var_name(name) for name in self.env_vars})
        )
        object.__setattr__(self, "env_vars", normalized_vars)

        if self.extensions is not None:
            validated_ext = validate_extensions_dict(self.extensions)
            object.__setattr__(self, "extensions", validated_ext)
