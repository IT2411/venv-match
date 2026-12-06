"""Capability discovery contract for downstream tooling and integrations."""

import importlib.util
import sys

API_VERSION: str = "1.0"

_CORE_CAPABILITIES: frozenset[str] = frozenset(
    {
        "external_capture",
        "install_plans",
        "index_routing",
        "snapshot_extensions",
        "venv_validation",
        "workspace_providers",
    }
)


def _has_project_extra() -> bool:
    """Return True if optional [project] extra dependencies are importable."""
    if importlib.util.find_spec("packaging") is None:
        return False
    if sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None:
        return False
    return True


def get_capabilities() -> frozenset[str]:
    """Compute the active set of supported capabilities in the current environment."""
    caps = set(_CORE_CAPABILITIES)
    if _has_project_extra():
        caps.add("project_manifests")
    return frozenset(caps)


CAPABILITIES: frozenset[str] = get_capabilities()


def has_capability(name: str) -> bool:
    """Return True if the named capability is available in this installation."""
    return name in get_capabilities()
