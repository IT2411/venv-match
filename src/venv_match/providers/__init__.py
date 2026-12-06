"""Multi-ecosystem environment provider framework (Track 2)."""

from venv_match.providers.base import (
    EnvProvider,
    ProviderDetection,
    ProviderSnapshot,
    find_executable,
    run_probe_command,
)
from venv_match.providers.conda_provider import CondaProvider
from venv_match.providers.container_provider import ContainerAndNixProvider
from venv_match.providers.go_provider import GoProvider
from venv_match.providers.jvm_provider import JvmProvider
from venv_match.providers.node_provider import NodeProvider
from venv_match.providers.python_provider import PythonVenvProvider
from venv_match.providers.registry import (
    ProviderRegistry,
    build_default_registry,
    capture_workspace,
    default_registry,
    detect_environments,
)
from venv_match.providers.ruby_provider import RubyProvider
from venv_match.providers.rust_provider import RustProvider

__all__ = [
    "CondaProvider",
    "ContainerAndNixProvider",
    "EnvProvider",
    "GoProvider",
    "JvmProvider",
    "NodeProvider",
    "ProviderDetection",
    "ProviderRegistry",
    "ProviderSnapshot",
    "PythonVenvProvider",
    "RubyProvider",
    "RustProvider",
    "build_default_registry",
    "capture_workspace",
    "default_registry",
    "detect_environments",
    "find_executable",
    "run_probe_command",
]
