"""Venv Match — Python environment comparison, diagnostics, and recreation library."""

from venv_match.capabilities import (
    API_VERSION,
    CAPABILITIES,
    get_capabilities,
    has_capability,
)
from venv_match.compare import ComparisonReport, Difference, compare
from venv_match.config import CaptureConfig
from venv_match.exceptions import (
    CollectionError,
    ComparisonError,
    DependencyInstallError,
    EnvironmentNotFoundError,
    EnvironmentValidationError,
    InvalidIgnorePathError,
    InvalidIndexUrlError,
    InvalidPackageSpecError,
    MissingExtraError,
    RuntimeNotFoundError,
    SchemaVersionError,
    SnapshotError,
    SnapshotFormatError,
    SnapshotSizeLimitError,
    SubprocessTimeoutError,
    UnsupportedSchemaVersionError,
    VenvCreationError,
    VenvMatchError,
)
from venv_match.install_plan import (
    InstallPhase,
    InstallPlan,
    PhaseExecutionResult,
    VenvActionResult,
    install_packages,
    load_install_plan,
)
from venv_match.project import (
    DiagnosticFinding,
    DiagnosticReport,
    ManifestEntry,
    ManifestWarning,
    ProjectManifest,
    diagnose_project,
    inspect_project,
)
from venv_match.recreate import CreateVenvResult, create_venv, export_requirements
from venv_match.snapshot import PACKAGE_VERSION, Snapshot, capture, load_snapshot
from venv_match.validate import ValidationIssue, ValidationResult, validate_venv

__version__ = PACKAGE_VERSION

__all__ = [
    "__version__",
    "API_VERSION",
    "CAPABILITIES",
    "get_capabilities",
    "has_capability",
    "CaptureConfig",
    "ComparisonReport",
    "CreateVenvResult",
    "DiagnosticFinding",
    "DiagnosticReport",
    "Difference",
    "InstallPhase",
    "InstallPlan",
    "ManifestEntry",
    "ManifestWarning",
    "PhaseExecutionResult",
    "ProjectManifest",
    "Snapshot",
    "ValidationIssue",
    "ValidationResult",
    "VenvActionResult",
    "capture",
    "compare",
    "create_venv",
    "diagnose_project",
    "export_requirements",
    "inspect_project",
    "install_packages",
    "load_install_plan",
    "load_snapshot",
    "validate_venv",
    "VenvMatchError",
    "SnapshotError",
    "SnapshotFormatError",
    "SnapshotSizeLimitError",
    "SchemaVersionError",
    "UnsupportedSchemaVersionError",
    "CollectionError",
    "ComparisonError",
    "EnvironmentNotFoundError",
    "RuntimeNotFoundError",
    "InvalidPackageSpecError",
    "InvalidIndexUrlError",
    "InvalidIgnorePathError",
    "VenvCreationError",
    "DependencyInstallError",
    "EnvironmentValidationError",
    "SubprocessTimeoutError",
    "MissingExtraError",
]
