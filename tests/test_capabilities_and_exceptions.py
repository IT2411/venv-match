"""Unit tests for Phase 11 capability discovery and typed exception hierarchy."""

from unittest.mock import patch

import venv_match
from venv_match import (
    API_VERSION,
    CAPABILITIES,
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
    get_capabilities,
    has_capability,
)


def test_api_version_and_core_capabilities() -> None:
    assert API_VERSION == "1.0"
    for cap in (
        "external_capture",
        "install_plans",
        "index_routing",
        "snapshot_extensions",
        "venv_validation",
    ):
        assert cap in CAPABILITIES
        assert has_capability(cap) is True
    assert has_capability("nonexistent_capability") is False


def test_project_manifests_capability_reflects_optional_extra() -> None:
    with patch("venv_match.capabilities._has_project_extra", return_value=False):
        assert "project_manifests" not in get_capabilities()
        assert has_capability("project_manifests") is False

    with patch("venv_match.capabilities._has_project_extra", return_value=True):
        assert "project_manifests" in get_capabilities()
        assert has_capability("project_manifests") is True


def test_exception_hierarchy_and_backwards_compat_aliases() -> None:
    assert SnapshotFormatError is SnapshotError
    assert UnsupportedSchemaVersionError is SchemaVersionError

    assert issubclass(SnapshotError, VenvMatchError)
    assert issubclass(SnapshotSizeLimitError, SnapshotError)
    assert issubclass(SchemaVersionError, SnapshotError)
    assert issubclass(InvalidPackageSpecError, SnapshotError)
    assert issubclass(InvalidIgnorePathError, ComparisonError)
    assert issubclass(EnvironmentNotFoundError, CollectionError)
    assert issubclass(RuntimeNotFoundError, CollectionError)
    assert issubclass(VenvCreationError, CollectionError)
    assert issubclass(DependencyInstallError, CollectionError)
    assert issubclass(SubprocessTimeoutError, CollectionError)
    assert issubclass(InvalidIndexUrlError, VenvMatchError)
    assert issubclass(EnvironmentValidationError, VenvMatchError)
    assert issubclass(MissingExtraError, VenvMatchError)


def test_exception_code_and_details_serialization() -> None:
    err = InvalidPackageSpecError(
        "Bad spec",
        details={"spec": "--evil"},
    )
    assert err.code == "VM_INVALID_PACKAGE_SPEC"
    assert err.details == {"spec": "--evil"}
    assert err.to_dict() == {
        "code": "VM_INVALID_PACKAGE_SPEC",
        "error_type": "InvalidPackageSpecError",
        "message": "Bad spec",
        "details": {"spec": "--evil"},
    }

    custom = VenvMatchError("Custom", code="VM_CUSTOM", details={"k": 1})
    assert custom.code == "VM_CUSTOM"
    assert custom.details == {"k": 1}
    assert venv_match.__version__ == "0.3.0"
