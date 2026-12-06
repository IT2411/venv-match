"""Optional static project manifest inspection and diagnostics (venv-match[project])."""

from venv_match.project.diagnose import (
    DiagnosticFinding,
    DiagnosticReport,
    diagnose_project,
)
from venv_match.project.manifest import (
    ManifestEntry,
    ManifestWarning,
    ProjectManifest,
    inspect_project,
)

__all__ = [
    "DiagnosticFinding",
    "DiagnosticReport",
    "ManifestEntry",
    "ManifestWarning",
    "ProjectManifest",
    "diagnose_project",
    "inspect_project",
]
