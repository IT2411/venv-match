"""Multi-ecosystem environment provider framework (Track 2)."""

from venv_match.providers.base import (
    EnvProvider,
    ProviderDetection,
    ProviderSnapshot,
    find_executable,
    run_probe_command,
)
from venv_match.providers.python_provider import PythonVenvProvider
from venv_match.providers.registry import (
    ProviderRegistry,
    build_default_registry,
    capture_workspace,
    default_registry,
    detect_environments,
)

__all__ = [
    "EnvProvider",
    "ProviderDetection",
    "ProviderRegistry",
    "ProviderSnapshot",
    "PythonVenvProvider",
    "build_default_registry",
    "capture_workspace",
    "default_registry",
    "detect_environments",
    "find_executable",
    "run_probe_command",
]
