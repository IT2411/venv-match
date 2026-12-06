"""Unit, integration, and security tests for Phase 15 validate_venv (FR-05)."""

import platform
import subprocess
import venv
from pathlib import Path
from unittest.mock import patch

import pytest

from venv_match import (
    EnvironmentNotFoundError,
    EnvironmentValidationError,
    ValidationResult,
    validate_venv,
)


def test_validate_venv_missing_env_raises_environment_not_found(
    tmp_path: Path,
) -> None:
    with pytest.raises(EnvironmentNotFoundError):
        validate_venv(tmp_path / "missing-venv")


@pytest.mark.parametrize(
    "bad_module",
    [
        "os; import sys",
        "json\nimport os",
        "123invalid",
        "a..b",
        "",
        "   ",
        "os && whoami",
    ],
)
def test_validate_venv_rejects_unsafe_module_names(
    tmp_path: Path, bad_module: str
) -> None:
    with pytest.raises(
        EnvironmentValidationError, match="Invalid Python module identifier"
    ):
        validate_venv(tmp_path, verify_imports=[bad_module])


def test_validate_real_bare_venv_passing_and_failing_checks(tmp_path: Path) -> None:
    venv_dir = tmp_path / "bare-venv"
    venv.EnvBuilder(with_pip=False).create(venv_dir)

    py_major_minor = ".".join(platform.python_version_tuple()[:2])

    # Passing validation with stdlib import check and no-pip graceful warning
    res_ok = validate_venv(
        venv_dir,
        expected_python_prefix=py_major_minor,
        check_dependency_consistency=True,
        verify_imports=("json", "pathlib"),
    )
    assert isinstance(res_ok, ValidationResult)
    assert res_ok.is_valid is True
    assert res_ok.issues == ()
    assert res_ok.checked_imports == ("json", "pathlib")
    assert res_ok.pip_check_executed is False
    assert any("pip" in w for w in res_ok.warnings)

    # Failing validation: wrong python prefix, missing package, nonexistent module import
    res_fail = validate_venv(
        venv_dir,
        expected_python_prefix="3.99",
        expected_packages={"nonexistent-pkg": "==1.0.0"},
        check_dependency_consistency=False,
        verify_imports=("this_module_definitely_does_not_exist_xyz",),
    )
    assert res_fail.is_valid is False
    codes = {issue.code for issue in res_fail.issues}
    assert codes == {"VM-VAL-PY-001", "VM-VAL-PKG-001", "VM-VAL-IMP-001"}

    serialized = res_fail.to_dict()
    assert serialized["is_valid"] is False
    assert len(serialized["issues"]) == 3


def test_validate_venv_parses_pip_check_broken_dependencies(tmp_path: Path) -> None:
    venv_dir = tmp_path / "pip-check-venv"
    venv.EnvBuilder(with_pip=False).create(venv_dir)

    real_run = subprocess.run

    def _patched_run(
        cmd: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        if len(cmd) >= 4 and cmd[1:4] == ["-m", "pip", "check"]:
            return subprocess.CompletedProcess(
                cmd,
                1,
                stdout="torchvision 0.21.0 requires torch==2.6.0, which is not installed.\n",
                stderr="",
            )
        return real_run(cmd, **kwargs)  # type: ignore[call-overload]

    with patch("venv_match.validate.subprocess.run", side_effect=_patched_run):
        res = validate_venv(venv_dir, check_dependency_consistency=True)

    assert res.pip_check_executed is True
    assert res.is_valid is False
    assert len(res.issues) == 1
    assert res.issues[0].code == "VM-VAL-DEP-001"
    assert "torchvision 0.21.0" in res.issues[0].message


def test_validate_venv_expected_package_version_mismatch_and_range(
    tmp_path: Path,
) -> None:
    venv_dir = tmp_path / "pkg-ver-venv"
    venv.EnvBuilder(with_pip=False).create(venv_dir)

    # Mock capture to return known installed packages
    from venv_match import Snapshot

    fake_snap = Snapshot.from_dict(
        {
            "schema_version": "1.0",
            "venv_match_version": "0.3.0",
            "captured_at": "2026-10-20T12:00:00Z",
            "sections": {
                "python": {
                    "implementation": "CPython",
                    "version": "3.12.5",
                    "version_info": [3, 12, 5],
                    "executable": str(venv_dir / "bin" / "python"),
                    "prefix": str(venv_dir),
                    "base_prefix": "/usr",
                    "is_venv": True,
                },
                "packages": {
                    "numpy": "2.1.1",
                    "torch": "2.6.0+rocm6.2",
                },
            },
            "collection": {
                "completed_sections": ["python", "packages"],
                "errors": [],
            },
        }
    )

    with patch("venv_match.validate.capture", return_value=fake_snap):
        ok_res = validate_venv(
            venv_dir,
            expected_python_prefix="3.12",
            expected_packages={
                "NumPy": ">=2.0,<3.0",
                "torch": "2.6.0+rocm6.2",
            },
            check_dependency_consistency=False,
        )
        assert ok_res.is_valid is True

        bad_res = validate_venv(
            venv_dir,
            expected_packages={"numpy": "<2.0"},
            check_dependency_consistency=False,
        )
        assert bad_res.is_valid is False
        assert bad_res.issues[0].code == "VM-VAL-PKG-002"
