"""Static project vs. environment diagnostics with external_constraints (FR-03)."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from venv_match.project._compat import require_packaging
from venv_match.project.manifest import ProjectManifest
from venv_match.rules import SEVERITY_ORDER
from venv_match.schema import normalize_package_name
from venv_match.snapshot import Snapshot


@dataclass(frozen=True)
class DiagnosticFinding:
    """A single static diagnostic finding comparing a ProjectManifest against a Snapshot."""

    rule_id: str
    severity: str
    message: str
    evidence: dict[str, Any]
    remediation: str | None = None
    basis: str = "static_metadata"

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "message": self.message,
            "evidence": dict(self.evidence),
            "remediation": self.remediation,
            "basis": self.basis,
        }


@dataclass(frozen=True)
class DiagnosticReport:
    """Structured report returned by diagnose_project()."""

    project_path: str
    findings: tuple[DiagnosticFinding, ...]
    evaluated_entries: int
    skipped_by_marker: int
    basis: str = "static_metadata"

    @property
    def has_errors(self) -> bool:
        return any(f.severity in ("critical", "high") for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_path": self.project_path,
            "has_errors": self.has_errors,
            "evaluated_entries": self.evaluated_entries,
            "skipped_by_marker": self.skipped_by_marker,
            "basis": self.basis,
            "findings": [f.to_dict() for f in self.findings],
        }


def _build_marker_environment(
    snapshot: Snapshot,
    *,
    target_python: str | None = None,
    target_platform: str | None = None,
) -> dict[str, str]:
    py_sec = snapshot.sections.get("python", {})
    plat_sec = snapshot.sections.get("platform", {})

    py_ver = target_python if target_python else str(py_sec.get("version", "3.10.0"))
    parts = py_ver.split(".")
    py_short = ".".join(parts[:2]) if len(parts) >= 2 else py_ver

    raw_sys = (
        target_platform if target_platform else str(plat_sec.get("system") or "Linux")
    )
    sys_lower = raw_sys.lower()
    if sys_lower.startswith("win"):
        sys_platform = "win32"
        os_name = "nt"
        platform_system = "Windows"
    elif sys_lower in ("darwin", "macos", "osx"):
        sys_platform = "darwin"
        os_name = "posix"
        platform_system = "Darwin"
    else:
        sys_platform = "linux"
        os_name = "posix"
        platform_system = "Linux"

    return {
        "os_name": os_name,
        "sys_platform": sys_platform,
        "platform_system": platform_system,
        "platform_machine": str(plat_sec.get("machine") or "x86_64"),
        "platform_release": str(plat_sec.get("release") or ""),
        "platform_python_implementation": str(
            py_sec.get("implementation") or "CPython"
        ),
        "python_version": py_short,
        "python_full_version": py_ver,
        "implementation_name": str(py_sec.get("implementation") or "cpython").lower(),
        "implementation_version": py_ver,
    }


def diagnose_project(
    snapshot: Snapshot,
    manifest: ProjectManifest,
    *,
    external_constraints: Sequence[str] | None = None,
    target_python: str | None = None,
    target_platform: str | None = None,
) -> DiagnosticReport:
    """Evaluate a ProjectManifest and optional external_constraints against a Snapshot."""
    Requirement, SpecifierSet, Version, Marker = require_packaging()

    findings: list[DiagnosticFinding] = []
    marker_env = _build_marker_environment(
        snapshot,
        target_python=target_python,
        target_platform=target_platform,
    )
    actual_py_str = marker_env["python_full_version"]

    # 1. Manifest warnings (e.g. dynamic setup.py VM-MAN-001)
    for warn in manifest.warnings:
        findings.append(
            DiagnosticFinding(
                rule_id=warn.code,
                severity="info",
                message=warn.message,
                evidence={"source_file": warn.source_file},
            )
        )

    # 2. Evaluate requires-python (VM-PY-001)
    if manifest.requires_python:
        try:
            req_py_spec = SpecifierSet(manifest.requires_python)
            if Version(actual_py_str) not in req_py_spec:
                findings.append(
                    DiagnosticFinding(
                        rule_id="VM-PY-001",
                        severity="critical",
                        message=(
                            f"Environment Python version '{actual_py_str}' does not satisfy "
                            f"project requires-python '{manifest.requires_python}'."
                        ),
                        evidence={
                            "python_version": actual_py_str,
                            "requires_python": manifest.requires_python,
                        },
                        remediation=(
                            f"Use a Python interpreter matching '{manifest.requires_python}'."
                        ),
                    )
                )
        except Exception as exc:
            findings.append(
                DiagnosticFinding(
                    rule_id="VM-MAN-002",
                    severity="low",
                    message=f"Could not evaluate requires-python '{manifest.requires_python}': {exc}",
                    evidence={"requires_python": manifest.requires_python},
                )
            )

    # 3. Evaluate declared manifest entries against installed snapshot packages
    installed_pkgs: dict[str, str] = snapshot.sections.get("packages", {})
    evaluated_entries = 0
    skipped_by_marker = 0

    for entry in manifest.entries:
        if entry.marker:
            try:
                if not Marker(entry.marker).evaluate(marker_env):
                    skipped_by_marker += 1
                    continue
            except Exception:
                pass

        evaluated_entries += 1
        if entry.is_constraint:
            # Constraints only apply if the package is installed
            if entry.name not in installed_pkgs:
                continue
        elif entry.name not in installed_pkgs:
            findings.append(
                DiagnosticFinding(
                    rule_id="VM-DEP-001",
                    severity="high",
                    message=(
                        f"Required package '{entry.name}' (declared in {entry.source_file}) "
                        "is missing from the environment."
                    ),
                    evidence={
                        "package": entry.name,
                        "declared_spec": entry.raw_spec,
                        "source_file": entry.source_file,
                        "group": entry.group,
                    },
                    remediation=f"Install '{entry.raw_spec}' into the target environment.",
                )
            )
            continue

        if entry.specifier:
            installed_ver = installed_pkgs[entry.name]
            try:
                spec_set = SpecifierSet(entry.specifier)
                if Version(installed_ver) not in spec_set:
                    findings.append(
                        DiagnosticFinding(
                            rule_id="VM-DEP-002",
                            severity="high",
                            message=(
                                f"Installed package '{entry.name}=={installed_ver}' violates "
                                f"project requirement '{entry.raw_spec}' ({entry.source_file})."
                            ),
                            evidence={
                                "package": entry.name,
                                "installed_version": installed_ver,
                                "declared_spec": entry.raw_spec,
                                "source_file": entry.source_file,
                            },
                            remediation=(
                                f"Update '{entry.name}' to satisfy '{entry.specifier}'."
                            ),
                        )
                    )
            except Exception:
                pass

    # 4. Evaluate caller-supplied external_constraints (VM-DEP-003)
    if external_constraints:
        for raw_constraint in external_constraints:
            cleaned = raw_constraint.strip()
            if not cleaned:
                continue
            try:
                req = Requirement(cleaned)
            except Exception as exc:
                findings.append(
                    DiagnosticFinding(
                        rule_id="VM-MAN-002",
                        severity="low",
                        message=f"Could not parse external constraint '{cleaned}': {exc}",
                        evidence={"constraint": cleaned},
                    )
                )
                continue

            if req.marker is not None and not req.marker.evaluate(marker_env):
                continue

            pkg_name = normalize_package_name(req.name)
            if pkg_name not in installed_pkgs:
                findings.append(
                    DiagnosticFinding(
                        rule_id="VM-DEP-003",
                        severity="high",
                        message=(
                            f"External constraint '{cleaned}' requires package '{pkg_name}', "
                            "which is not installed in the environment."
                        ),
                        evidence={
                            "package": pkg_name,
                            "external_constraint": cleaned,
                            "installed_version": None,
                        },
                        remediation=f"Install '{cleaned}' to satisfy the external constraint.",
                    )
                )
                continue

            installed_ver = installed_pkgs[pkg_name]
            if req.specifier and Version(installed_ver) not in req.specifier:
                findings.append(
                    DiagnosticFinding(
                        rule_id="VM-DEP-003",
                        severity="high",
                        message=(
                            f"Installed package '{pkg_name}=={installed_ver}' conflicts with "
                            f"external constraint '{cleaned}'."
                        ),
                        evidence={
                            "package": pkg_name,
                            "installed_version": installed_ver,
                            "external_constraint": cleaned,
                        },
                        remediation=(
                            f"Reinstall '{pkg_name}' with a version matching '{cleaned}'."
                        ),
                    )
                )

    sev_rank = {**SEVERITY_ORDER, "info": 0}
    findings.sort(key=lambda f: (-sev_rank.get(f.severity, 0), f.rule_id, f.message))

    return DiagnosticReport(
        project_path=str(manifest.project_path),
        findings=tuple(findings),
        evaluated_entries=evaluated_entries,
        skipped_by_marker=skipped_by_marker,
    )
