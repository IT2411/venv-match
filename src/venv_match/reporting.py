"""Terminal and JSON report formatting with privacy and redaction enforcement."""

import copy
import json
from typing import Any

from venv_match.collectors.environment import is_secret_variable_name
from venv_match.compare import ComparisonReport, Difference
from venv_match.snapshot import Snapshot

REDACTED_PLACEHOLDER = "<redacted>"


def _sanitize_env_entry(
    var_name: str,
    entry: Any,
    *,
    redact_all_values: bool = False,
) -> Any:
    if not isinstance(entry, dict):
        return entry
    sanitized = copy.deepcopy(entry)
    if (
        "value" in sanitized
        and sanitized["value"] is not None
        and (redact_all_values or is_secret_variable_name(var_name))
    ):
        sanitized["value"] = REDACTED_PLACEHOLDER
    return sanitized


def redact_extension_payload(value: Any, *, key_name: str | None = None) -> Any:
    """Recursively redact values under secret-like keys inside extension payloads."""
    if key_name is not None and is_secret_variable_name(key_name):
        if value is not None:
            return REDACTED_PLACEHOLDER
        return None
    if isinstance(value, dict):
        return {k: redact_extension_payload(v, key_name=k) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_extension_payload(item) for item in value]
    return copy.deepcopy(value)


def _sanitize_difference_dict(
    diff_dict: dict[str, Any],
    *,
    redact_all_env_values: bool = False,
) -> dict[str, Any]:
    out = copy.deepcopy(diff_dict)
    path = str(out.get("path", ""))
    if path.startswith("sections.environment."):
        var_name = path.removeprefix("sections.environment.")
        out["baseline"] = _sanitize_env_entry(
            var_name,
            out.get("baseline"),
            redact_all_values=redact_all_env_values,
        )
        out["current"] = _sanitize_env_entry(
            var_name,
            out.get("current"),
            redact_all_values=redact_all_env_values,
        )
    elif path.startswith("extensions."):
        leaf_key = path.rsplit(".", 1)[-1]
        out["baseline"] = redact_extension_payload(
            out.get("baseline"), key_name=leaf_key
        )
        out["current"] = redact_extension_payload(out.get("current"), key_name=leaf_key)
    return out


def redact_report_dict(
    report: ComparisonReport,
    *,
    redact_all_env_values: bool = False,
) -> dict[str, Any]:
    """Return a JSON-serializable report dictionary with privacy redaction applied."""
    raw = report.to_dict()
    raw["differences"] = [
        _sanitize_difference_dict(d, redact_all_env_values=redact_all_env_values)
        for d in raw["differences"]
    ]
    return raw


def format_comparison_json(
    report: ComparisonReport,
    *,
    redact_all_env_values: bool = False,
) -> str:
    """Format a ComparisonReport as deterministic, privacy-redacted UTF-8 JSON."""
    sanitized = redact_report_dict(report, redact_all_env_values=redact_all_env_values)
    return json.dumps(sanitized, indent=2, sort_keys=False) + "\n"


def _format_value_for_text(
    diff: Difference,
    side_value: Any,
    *,
    redact_all_env_values: bool = False,
) -> str:
    if diff.path.startswith("sections.environment.") and isinstance(side_value, dict):
        var_name = diff.path.removeprefix("sections.environment.")
        sanitized = _sanitize_env_entry(
            var_name, side_value, redact_all_values=redact_all_env_values
        )
        present = bool(sanitized.get("present"))
        if not present:
            return "absent"
        if "value" in sanitized and sanitized["value"] is not None:
            return f"present (value={json.dumps(sanitized['value'])})"
        return "present"
    if diff.path.startswith("extensions."):
        leaf_key = diff.path.rsplit(".", 1)[-1]
        side_value = redact_extension_payload(side_value, key_name=leaf_key)
    if side_value is None:
        return "<none>"
    if isinstance(side_value, str):
        return side_value
    return json.dumps(side_value)


def format_comparison_text(
    report: ComparisonReport,
    *,
    redact_all_env_values: bool = False,
) -> str:
    """Format a ComparisonReport into a human-readable terminal report."""
    lines: list[str] = [
        "Venv Match Comparison Report",
        "============================",
        f"Summary: {report.summary()}",
    ]

    if report.ignored_paths:
        lines.append(
            f"Ignored paths ({len(report.ignored_paths)}): "
            f"{', '.join(report.ignored_paths)}"
        )

    if report.diagnostics:
        lines.append("")
        lines.append("Diagnostics (Prioritized for Investigation):")
        for diag in report.diagnostics:
            lines.append(
                f"  - [{diag.severity.upper()}] {diag.rule_id}: {diag.message}"
            )
            lines.append(f"    Next step: {diag.recommendation}")
            lines.append(f"    Triggered by: {', '.join(diag.paths)}")

    if report.differences:
        lines.append("")
        lines.append("Observed Differences:")
        for diff in report.differences:
            b_str = _format_value_for_text(
                diff, diff.baseline, redact_all_env_values=redact_all_env_values
            )
            c_str = _format_value_for_text(
                diff, diff.current, redact_all_env_values=redact_all_env_values
            )
            lines.append(
                f"  - [{diff.severity.upper()}] {diff.path} ({diff.change_type}): "
                f"{b_str} -> {c_str}"
            )
            lines.append(f"    Note: {diff.explanation}")

    return "\n".join(lines) + "\n"


def format_inspection_text(
    snapshot: Snapshot,
    *,
    redact_all_env_values: bool = False,
) -> str:
    """Format a Snapshot into a human-readable inspection summary."""
    sections = snapshot.sections
    lines: list[str] = [
        "Venv Match Snapshot Inspection",
        "==============================",
        f"Schema version:     {snapshot.schema_version}",
        f"Venv Match version: {snapshot.venv_match_version}",
        f"Captured at:        {snapshot.captured_at}",
        f"Completed sections: {', '.join(snapshot.completed_sections)}",
    ]

    if snapshot.collection_errors:
        lines.append(f"Collection errors:  {len(snapshot.collection_errors)}")
        for err in snapshot.collection_errors:
            lines.append(f"  - {err['section']}: {err['message']}")

    py_sec = sections.get("python", {})
    lines.extend(
        [
            "",
            "Python:",
            f"  Implementation: {py_sec.get('implementation')}",
            f"  Version:        {py_sec.get('version')}",
            f"  Executable:     {py_sec.get('executable')}",
            f"  Virtualenv:     {py_sec.get('is_venv')}",
        ]
    )

    if "platform" in sections:
        plat = sections["platform"]
        lines.extend(
            [
                "",
                "Platform:",
                f"  System:         {plat.get('system')}",
                f"  Release:        {plat.get('release')}",
                f"  Machine:        {plat.get('machine')}",
            ]
        )

    if "packages" in sections:
        pkgs = sections["packages"]
        lines.append("")
        lines.append(f"Packages ({len(pkgs)} installed):")
        for pkg_name, pkg_ver in pkgs.items():
            lines.append(f"  - {pkg_name}=={pkg_ver}")

    if "runtime" in sections:
        rt = sections["runtime"]
        lines.extend(
            [
                "",
                "Runtime:",
                f"  Working dir:    {rt.get('working_directory')}",
                f"  Timezone:       {rt.get('timezone')}",
                f"  Locale:         {rt.get('locale')}",
            ]
        )
        if "capture_mode" in rt:
            lines.append(f"  Capture mode:   {rt.get('capture_mode')}")

    if "environment" in sections:
        env = sections["environment"]
        lines.append("")
        lines.append(f"Environment Variables ({len(env)} tracked):")
        for var_name, entry in env.items():
            sanitized = _sanitize_env_entry(
                var_name, entry, redact_all_values=redact_all_env_values
            )
            present = bool(sanitized.get("present"))
            if not present:
                status = "absent"
            elif "value" in sanitized and sanitized["value"] is not None:
                status = f"present (value={json.dumps(sanitized['value'])})"
            else:
                status = "present"
            lines.append(f"  - {var_name}: {status}")

    extensions = snapshot.extensions
    if extensions:
        lines.append("")
        lines.append(f"Extensions ({len(extensions)} namespace(s)):")
        for namespace, payload in extensions.items():
            redacted = redact_extension_payload(payload)
            lines.append(f"  - {namespace}: {json.dumps(redacted, sort_keys=True)}")

    return "\n".join(lines) + "\n"


def format_json_envelope(
    *,
    tool_version: str,
    status: str,
    data: dict[str, Any],
    warnings: list[str] | tuple[str, ...] = (),
    errors: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
) -> str:
    """Format a uniform versioned JSON envelope for machine-readable CLI commands."""
    from datetime import datetime, timezone

    timestamp_utc = (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    envelope: dict[str, Any] = {
        "schema_version": "1.0",
        "tool": "venv-match",
        "tool_version": tool_version,
        "timestamp_utc": timestamp_utc,
        "status": status,
        "data": data,
        "warnings": list(warnings),
        "errors": list(errors),
    }
    return json.dumps(envelope, indent=2, sort_keys=False) + "\n"


def format_validation_text(result: Any) -> str:
    """Format a ValidationResult into a human-readable terminal report."""
    status = "VALID" if result.is_valid else "FAILED"
    lines: list[str] = [
        "Venv Match Environment Validation",
        "=================================",
        f"Target env:     {result.target_env}",
        f"Interpreter:    {result.venv_python}",
        f"Python version: {result.python_version}",
        f"Status:         {status}",
    ]
    if result.checked_imports:
        lines.append(f"Checked imports: {', '.join(result.checked_imports)}")
    if result.warnings:
        lines.append("")
        lines.append(f"Warnings ({len(result.warnings)}):")
        for warn in result.warnings:
            lines.append(f"  - {warn}")
    if result.issues:
        lines.append("")
        lines.append(f"Issues ({len(result.issues)}):")
        for issue in result.issues:
            lines.append(
                f"  - [{issue.severity.upper()}] {issue.code} ({issue.check}): {issue.message}"
            )
    return "\n".join(lines) + "\n"


def format_action_result_text(result: Any) -> str:
    """Format a VenvActionResult into a human-readable terminal summary."""
    prefix = "[Dry Run] " if result.dry_run else ""
    lines: list[str] = [
        f"{prefix}Venv Match Action Summary",
        "=========================",
        f"Target env:  {result.target_dir}",
        f"Installer:   {result.installer_used}",
        f"Phases:      {len(result.phases)}",
    ]
    for phase in result.phases:
        pkg_summary = ", ".join(phase.packages) if phase.packages else "<none>"
        lines.append(f"  - Phase '{phase.name}': {pkg_summary}")
        if phase.applied_constraints:
            lines.append(f"    Constraints: {', '.join(phase.applied_constraints)}")
        if result.dry_run and phase.command:
            lines.append(f"    Command: {' '.join(phase.command)}")
    if result.warnings:
        lines.append("")
        lines.append("Warnings:")
        for warn in result.warnings:
            lines.append(f"  - {warn}")
    return "\n".join(lines) + "\n"


def format_project_diagnosis_text(report: Any) -> str:
    """Format a static ProjectManifest DiagnosticReport for terminal output."""
    status = "ISSUES DETECTED" if report.has_errors else "OK"
    lines: list[str] = [
        "Venv Match Project Diagnostics",
        "==============================",
        f"Project path:      {report.project_path}",
        f"Basis:             {report.basis}",
        f"Evaluated entries: {report.evaluated_entries} (skipped by marker: {report.skipped_by_marker})",
        f"Status:            {status}",
    ]
    if report.findings:
        lines.append("")
        lines.append(f"Findings ({len(report.findings)}):")
        for finding in report.findings:
            lines.append(
                f"  - [{finding.severity.upper()}] {finding.rule_id}: {finding.message}"
            )
            if finding.remediation:
                lines.append(f"    Remediation: {finding.remediation}")
    else:
        lines.append("No project dependency issues detected.")
    return "\n".join(lines) + "\n"


def format_detections_text(detections: tuple[Any, ...], workspace_path: str) -> str:
    """Format workspace environment detections into a readable terminal summary."""
    detected = [d for d in detections if d.detected]
    lines: list[str] = [
        "Venv Match Workspace Environment Detection",
        "==========================================",
        f"Workspace: {workspace_path}",
        f"Detected:  {len(detected)} of {len(detections)} ecosystem(s)",
    ]
    if detected:
        lines.append("")
        lines.append("Detected Ecosystems:")
        for det in detected:
            mgr = f" (manager: {det.runtime_manager})" if det.runtime_manager else ""
            lines.append(f"  - {det.ecosystem}: {det.display_name}{mgr}")
            if det.env_path:
                lines.append(f"    Env path: {det.env_path}")
            if det.markers_found:
                lines.append(f"    Markers:  {', '.join(det.markers_found)}")
    else:
        lines.append("No supported ecosystem markers or virtual environments detected.")
    return "\n".join(lines) + "\n"
