"""Explicit virtual environment health and import validation (FR-05)."""

import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from venv_match.config import CaptureConfig
from venv_match.exceptions import (
    EnvironmentValidationError,
    SubprocessTimeoutError,
)
from venv_match.external_probe import resolve_environment_python
from venv_match.schema import normalize_package_name
from venv_match.snapshot import Snapshot, capture

_MODULE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")
_PEP440_OP_PREFIXES = ("==", "!=", "<=", ">=", "~=", "===", "<", ">")


@dataclass(frozen=True)
class ValidationIssue:
    """A single structured finding produced during environment validation."""

    code: str
    severity: str
    check: str
    message: str
    details: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "check": self.check,
            "message": self.message,
            "details": dict(self.details),
        }


@dataclass(frozen=True)
class ValidationResult:
    """Structured outcome of validate_venv()."""

    target_env: Path
    venv_python: Path
    python_version: str
    is_valid: bool
    issues: tuple[ValidationIssue, ...]
    warnings: tuple[str, ...]
    checked_imports: tuple[str, ...]
    pip_check_executed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_env": str(self.target_env),
            "venv_python": str(self.venv_python),
            "python_version": self.python_version,
            "is_valid": self.is_valid,
            "issues": [issue.to_dict() for issue in self.issues],
            "warnings": list(self.warnings),
            "checked_imports": list(self.checked_imports),
            "pip_check_executed": self.pip_check_executed,
        }


def _validate_module_identifier(module_name: str) -> str:
    if not isinstance(module_name, str) or not _MODULE_NAME_RE.match(
        module_name.strip()
    ):
        raise EnvironmentValidationError(
            f"Invalid Python module identifier for import verification: '{module_name}'.",
            details={"module": module_name},
        )
    return module_name.strip()


def _matches_expected_version(installed_version: str, expected_spec: str) -> bool:
    """Match installed_version against an exact version or PEP 440 specifier (if packaging is installed)."""
    cleaned = expected_spec.strip()
    if not cleaned:
        return True

    is_range_spec = any(cleaned.startswith(op) for op in _PEP440_OP_PREFIXES) or (
        "," in cleaned
    )
    if not is_range_spec:
        return installed_version == cleaned

    try:
        from packaging.specifiers import SpecifierSet
        from packaging.version import Version

        spec_set = SpecifierSet(cleaned)
        return Version(installed_version) in spec_set
    except ImportError:
        if cleaned.startswith("=="):
            return installed_version == cleaned[2:].strip()
        raise EnvironmentValidationError(
            f"Version range check '{cleaned}' requires 'venv-match[project]' (packaging). "
            "Provide an exact version string or install 'venv-match[project]'.",
            details={"expected_spec": cleaned},
        ) from None
    except Exception as exc:
        raise EnvironmentValidationError(
            f"Invalid version specifier '{cleaned}': {exc}",
            details={"expected_spec": cleaned},
        ) from exc


def _matches_python_prefix(actual_version: str, expected_prefix: str) -> bool:
    cleaned = expected_prefix.strip()
    if not cleaned:
        return True
    if actual_version == cleaned:
        return True
    return actual_version.startswith(f"{cleaned}.")


def _run_pip_check(
    venv_python: Path,
    timeout_seconds: float,
) -> tuple[bool, list[ValidationIssue], list[str]]:
    """Run `python -m pip check` if pip is available and parse any dependency issues."""
    issues: list[ValidationIssue] = []
    warnings: list[str] = []

    try:
        proc = subprocess.run(
            [str(venv_python), "-m", "pip", "check"],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise SubprocessTimeoutError(
            f"'pip check' timed out after {timeout_seconds}s in '{venv_python}'.",
            details={
                "venv_python": str(venv_python),
                "timeout_seconds": timeout_seconds,
            },
        ) from exc
    except OSError as exc:
        warnings.append(f"Could not execute 'pip check': {exc}")
        return False, issues, warnings

    combined_stderr = (proc.stderr or "").strip()
    if proc.returncode != 0 and "No module named pip" in combined_stderr:
        warnings.append(
            "Skipped dependency consistency check because 'pip' is not installed in the target environment."
        )
        return False, issues, warnings

    if proc.returncode == 0:
        return True, issues, warnings

    output_lines = [
        line.strip()
        for line in (proc.stdout or "").splitlines()
        if line.strip() and "No broken requirements found" not in line
    ]
    if not output_lines and combined_stderr:
        output_lines = [combined_stderr[:500]]

    for line in output_lines:
        issues.append(
            ValidationIssue(
                code="VM-VAL-DEP-001",
                severity="high",
                check="pip_check",
                message=line,
                details={"raw_line": line},
            )
        )
    return True, issues, warnings


def _verify_single_import(
    venv_python: Path,
    module_name: str,
    timeout_seconds: float,
) -> ValidationIssue | None:
    """Import module_name inside an isolated (-I) subprocess of venv_python."""
    try:
        proc = subprocess.run(
            [str(venv_python), "-I", "-c", f"import {module_name}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise SubprocessTimeoutError(
            f"Import check for '{module_name}' timed out after {timeout_seconds}s.",
            details={"module": module_name, "timeout_seconds": timeout_seconds},
        ) from exc

    if proc.returncode == 0:
        return None

    stderr_excerpt = (proc.stderr or "").strip()[:500]
    return ValidationIssue(
        code="VM-VAL-IMP-001",
        severity="high",
        check="verify_imports",
        message=f"Failed to import module '{module_name}' in target environment.",
        details={
            "module": module_name,
            "returncode": proc.returncode,
            "stderr_excerpt": stderr_excerpt,
        },
    )


def validate_venv(
    target_env: Path | str,
    *,
    expected_python_prefix: str | None = None,
    expected_packages: Mapping[str, str | None] | None = None,
    check_dependency_consistency: bool = True,
    verify_imports: Sequence[str] = (),
    timeout_seconds: float = 60.0,
) -> ValidationResult:
    """Validate an existing virtual environment's interpreter, packages, deps, and imports."""
    if timeout_seconds <= 0:
        raise EnvironmentValidationError(
            "'timeout_seconds' must be a positive number.",
            details={"timeout_seconds": timeout_seconds},
        )

    validated_modules: list[str] = [
        _validate_module_identifier(mod) for mod in verify_imports
    ]

    target_path = Path(target_env)
    venv_python = resolve_environment_python(target_path)

    # 1. Boot interpreter and capture read-only metadata via FR-01 external probe
    snap: Snapshot = capture(
        CaptureConfig(
            target_env=target_path,
            include_packages=True,
            include_platform=False,
            include_runtime=False,
            probe_timeout_seconds=timeout_seconds,
        )
    )

    issues: list[ValidationIssue] = []
    warnings: list[str] = []

    actual_py_version = str(snap.sections["python"]["version"])
    if expected_python_prefix is not None and not _matches_python_prefix(
        actual_py_version, expected_python_prefix
    ):
        issues.append(
            ValidationIssue(
                code="VM-VAL-PY-001",
                severity="critical",
                check="python_version",
                message=(
                    f"Target environment Python version '{actual_py_version}' does not match "
                    f"expected prefix '{expected_python_prefix}'."
                ),
                details={
                    "actual_version": actual_py_version,
                    "expected_prefix": expected_python_prefix,
                },
            )
        )

    # 2. Verify expected packages
    installed_packages: dict[str, str] = snap.sections.get("packages", {})
    if expected_packages:
        for raw_name in sorted(expected_packages.keys()):
            norm_name = normalize_package_name(raw_name)
            expected_ver = expected_packages[raw_name]
            if norm_name not in installed_packages:
                issues.append(
                    ValidationIssue(
                        code="VM-VAL-PKG-001",
                        severity="high",
                        check="expected_packages",
                        message=f"Expected package '{norm_name}' is not installed.",
                        details={
                            "package": norm_name,
                            "expected_version": expected_ver,
                        },
                    )
                )
                continue

            installed_ver = installed_packages[norm_name]
            if expected_ver is not None and not _matches_expected_version(
                installed_ver, expected_ver
            ):
                issues.append(
                    ValidationIssue(
                        code="VM-VAL-PKG-002",
                        severity="high",
                        check="expected_packages",
                        message=(
                            f"Package '{norm_name}' version '{installed_ver}' does not satisfy "
                            f"expected '{expected_ver}'."
                        ),
                        details={
                            "package": norm_name,
                            "installed_version": installed_ver,
                            "expected_version": expected_ver,
                        },
                    )
                )

    # 3. Optional pip check
    pip_check_executed = False
    if check_dependency_consistency:
        pip_check_executed, pip_issues, pip_warnings = _run_pip_check(
            venv_python, timeout_seconds
        )
        issues.extend(pip_issues)
        warnings.extend(pip_warnings)

    # 4. Explicit isolated import smoke checks
    for mod_name in validated_modules:
        imp_issue = _verify_single_import(venv_python, mod_name, timeout_seconds)
        if imp_issue is not None:
            issues.append(imp_issue)

    return ValidationResult(
        target_env=target_path,
        venv_python=venv_python,
        python_version=actual_py_version,
        is_valid=len(issues) == 0,
        issues=tuple(issues),
        warnings=tuple(warnings),
        checked_imports=tuple(validated_modules),
        pip_check_executed=pip_check_executed,
    )
