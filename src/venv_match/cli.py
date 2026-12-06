"""Command-line interface entry point for Venv Match."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from venv_match.capabilities import API_VERSION, get_capabilities
from venv_match.compare import compare
from venv_match.config import CaptureConfig
from venv_match.exceptions import (
    CollectionError,
    ComparisonError,
    EnvironmentValidationError,
    InvalidIndexUrlError,
    MissingExtraError,
    SnapshotFormatError,
    UnsupportedSchemaVersionError,
)
from venv_match.install_plan import install_packages, load_install_plan
from venv_match.recreate import CreateVenvResult, create_venv, export_requirements
from venv_match.providers import capture_workspace, detect_environments
from venv_match.reporting import (
    format_action_result_text,
    format_comparison_json,
    format_comparison_text,
    format_detections_text,
    format_inspection_text,
    format_json_envelope,
    format_project_diagnosis_text,
    format_validation_text,
)
from venv_match.snapshot import (
    PACKAGE_VERSION,
    capture,
    load_snapshot,
    write_text_atomically,
)
from venv_match.validate import validate_venv

EXIT_SUCCESS = 0
EXIT_DIFF_THRESHOLD_MET = 1
EXIT_USAGE_ERROR = 2
EXIT_SNAPSHOT_LOAD_ERROR = 3
EXIT_COLLECTION_OR_IO_ERROR = 4
EXIT_UNSUPPORTED_SCHEMA = 5


class _CliArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that consistently raises SystemExit(2) on invalid arguments."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        sys.stderr.write(f"{self.prog}: error: {message}\n")
        raise SystemExit(EXIT_USAGE_ERROR)


def _build_parser() -> _CliArgumentParser:
    parser = _CliArgumentParser(
        prog="venv-match",
        description=(
            "Capture, inspect, compare, validate, and recreate Python runtime environments."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {PACKAGE_VERSION}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # capture subcommand
    capture_parser = subparsers.add_parser(
        "capture",
        help="Capture the current or an external Python environment into a JSON snapshot.",
    )
    capture_parser.add_argument(
        "--output",
        "-o",
        required=True,
        help="Path to write the output snapshot JSON file.",
    )
    ext_target_group = capture_parser.add_mutually_exclusive_group()
    ext_target_group.add_argument(
        "--target-env",
        default=None,
        metavar="PATH",
        help="Path to an external virtual environment to probe without installing venv-match inside it.",
    )
    ext_target_group.add_argument(
        "--python",
        dest="python_executable",
        default=None,
        metavar="PATH",
        help="Path to an external Python interpreter executable to probe.",
    )
    capture_parser.add_argument(
        "--probe-timeout",
        type=float,
        default=30.0,
        metavar="SECONDS",
        help="Timeout in seconds for external environment probing (default: 30.0).",
    )
    pkg_group = capture_parser.add_mutually_exclusive_group()
    pkg_group.add_argument(
        "--include-packages",
        dest="include_packages",
        action="store_true",
        default=True,
        help="Include installed package versions in the snapshot (default).",
    )
    pkg_group.add_argument(
        "--no-packages",
        dest="include_packages",
        action="store_false",
        help="Do not collect installed package versions.",
    )
    capture_parser.add_argument(
        "--env",
        dest="env_vars",
        action="append",
        default=[],
        metavar="NAME",
        help="Allowlist an environment variable name to record (repeatable).",
    )
    capture_parser.add_argument(
        "--env-values",
        dest="include_env_values",
        action="store_true",
        default=False,
        help="Record values for allowlisted non-secret environment variables.",
    )
    capture_parser.add_argument(
        "--workspace",
        default=None,
        metavar="PATH",
        help="Capture all detected polyglot environments in workspace PATH into Schema 1.1 extensions.",
    )
    capture_parser.add_argument(
        "--ecosystem",
        dest="ecosystems",
        action="append",
        default=None,
        metavar="SLUG",
        help="Limit --workspace capture to specific ecosystem provider(s) (repeatable).",
    )
    capture_parser.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help="Allow overwriting an existing output file.",
    )

    # compare subcommand
    compare_parser = subparsers.add_parser(
        "compare",
        help="Compare a baseline snapshot against a current snapshot.",
    )
    compare_parser.add_argument(
        "baseline",
        help="Path to the baseline snapshot JSON file.",
    )
    compare_parser.add_argument(
        "current",
        help="Path to the current snapshot JSON file.",
    )
    compare_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output report format (default: text).",
    )
    compare_parser.add_argument(
        "--fail-on-diff",
        action="store_true",
        default=False,
        help="Return exit code 1 if any non-ignored difference is detected.",
    )
    compare_parser.add_argument(
        "--min-severity",
        choices=("low", "medium", "high", "critical"),
        default=None,
        help="Return exit code 1 if any non-ignored difference meets or exceeds this severity.",
    )
    compare_parser.add_argument(
        "--ignore",
        dest="ignore_paths",
        action="append",
        default=[],
        metavar="PATH",
        help="Exact field or extension path to exclude from comparison (repeatable).",
    )

    # inspect subcommand
    inspect_parser = subparsers.add_parser(
        "inspect",
        help="Display metadata and a readable summary of a snapshot file.",
    )
    inspect_parser.add_argument(
        "snapshot",
        help="Path to the snapshot JSON file to inspect.",
    )

    # export subcommand
    export_parser = subparsers.add_parser(
        "export",
        help="Export pinned requirements (package==version) from a snapshot.",
    )
    export_parser.add_argument(
        "snapshot",
        help="Path to the snapshot JSON file.",
    )
    export_parser.add_argument(
        "--output",
        "-o",
        default=None,
        help="Optional path to write requirements.txt (prints to stdout if omitted).",
    )
    export_parser.add_argument(
        "--include-build-tools",
        action="store_true",
        default=False,
        help="Include pip, setuptools, and wheel in the exported requirements.",
    )
    export_parser.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help="Allow overwriting an existing output file.",
    )

    # create subcommand (supports positional snapshot OR --plan install-plan.json)
    create_parser = subparsers.add_parser(
        "create",
        help="Create a virtual environment and install packages from a snapshot or InstallPlan.",
    )
    create_parser.add_argument(
        "snapshot",
        nargs="?",
        default=None,
        help="Path to the snapshot JSON file (omit when using --plan).",
    )
    create_parser.add_argument(
        "--plan",
        default=None,
        metavar="PATH",
        help="Path to a multi-phase InstallPlan JSON file.",
    )
    create_parser.add_argument(
        "--target",
        "-t",
        default=".venv",
        help="Target directory for the new virtual environment (default: .venv).",
    )
    create_parser.add_argument(
        "--python",
        "-p",
        default=None,
        help="Python interpreter executable to use (defaults to current interpreter).",
    )
    create_parser.add_argument(
        "--include-build-tools",
        action="store_true",
        default=False,
        help="Also install pip, setuptools, and wheel versions from a snapshot.",
    )
    create_parser.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help="Allow replacing an existing target directory.",
    )
    create_parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Preview virtual environment creation and package installation without modifying disk.",
    )
    create_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # install subcommand (install packages from InstallPlan into existing venv)
    install_parser = subparsers.add_parser(
        "install",
        help="Install packages from a multi-phase InstallPlan into an existing virtual environment.",
    )
    install_parser.add_argument(
        "--env",
        "--target-env",
        dest="target_env",
        required=True,
        metavar="PATH",
        help="Path to the existing target virtual environment.",
    )
    install_parser.add_argument(
        "--plan",
        required=True,
        metavar="PATH",
        help="Path to the InstallPlan JSON file.",
    )
    install_parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Preview install commands without modifying the virtual environment.",
    )
    install_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # validate subcommand (FR-05)
    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate an existing virtual environment's interpreter, dependencies, and imports.",
    )
    validate_parser.add_argument(
        "target_env",
        help="Path to the virtual environment to validate.",
    )
    validate_parser.add_argument(
        "--expected-python",
        default=None,
        metavar="PREFIX",
        help="Expected Python version prefix (e.g. '3.12').",
    )
    dep_group = validate_parser.add_mutually_exclusive_group()
    dep_group.add_argument(
        "--check-deps",
        dest="check_deps",
        action="store_true",
        default=True,
        help="Run 'pip check' dependency consistency check (default).",
    )
    dep_group.add_argument(
        "--no-check-deps",
        dest="check_deps",
        action="store_false",
        help="Skip 'pip check' dependency consistency check.",
    )
    validate_parser.add_argument(
        "--verify-import",
        dest="verify_imports",
        action="append",
        default=[],
        metavar="MODULE",
        help="Verify that MODULE can be imported in an isolated subprocess (repeatable).",
    )
    validate_parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        metavar="SECONDS",
        help="Timeout in seconds for validation checks (default: 60.0).",
    )
    validate_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # diagnose subcommand (FR-03, requires venv-match[project])
    diagnose_parser = subparsers.add_parser(
        "diagnose",
        help="Statically diagnose project manifests against a snapshot or virtual environment.",
    )
    diagnose_parser.add_argument(
        "project_path",
        help="Path to the Python project directory containing manifests.",
    )
    diag_src = diagnose_parser.add_mutually_exclusive_group()
    diag_src.add_argument(
        "--env",
        "--target-env",
        dest="target_env",
        default=None,
        metavar="PATH",
        help="External virtual environment to probe and diagnose against.",
    )
    diag_src.add_argument(
        "--snapshot",
        default=None,
        metavar="PATH",
        help="Existing snapshot JSON file to diagnose against.",
    )
    diagnose_parser.add_argument(
        "--group",
        dest="include_groups",
        action="append",
        default=None,
        metavar="NAME",
        help="Optional dependency group/extra to include (repeatable).",
    )
    diagnose_parser.add_argument(
        "--constraint",
        dest="external_constraints",
        action="append",
        default=[],
        metavar="SPEC",
        help="External PEP 508 constraint to validate against (repeatable).",
    )
    diagnose_parser.add_argument(
        "--target-python",
        default=None,
        metavar="VERSION",
        help="Override Python version for marker and requires-python evaluation.",
    )
    diagnose_parser.add_argument(
        "--target-platform",
        default=None,
        metavar="OS",
        help="Override OS platform (Linux, Darwin, Windows) for marker evaluation.",
    )
    diagnose_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # detect subcommand (Track 2 polyglot workspace detection)
    detect_parser = subparsers.add_parser(
        "detect",
        help="Detect Python and polyglot virtual/runtime environments in a workspace.",
    )
    detect_parser.add_argument(
        "workspace_path",
        nargs="?",
        default=".",
        help="Workspace directory to scan (default: current directory).",
    )
    detect_parser.add_argument(
        "--ecosystem",
        dest="ecosystems",
        action="append",
        default=None,
        metavar="SLUG",
        help="Check only specific ecosystem provider(s) (repeatable).",
    )
    detect_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # capabilities subcommand (FR-06)
    caps_parser = subparsers.add_parser(
        "capabilities",
        help="Display machine-readable API version and supported capabilities.",
    )
    caps_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    return parser


def _handle_capture(args: argparse.Namespace) -> int:
    output_path = Path(args.output)
    if output_path.exists() and not args.overwrite:
        sys.stderr.write(
            f"Error: Output file '{output_path}' already exists. "
            "Use --overwrite to replace it.\n"
        )
        return EXIT_COLLECTION_OR_IO_ERROR

    if args.include_env_values and args.env_vars:
        sys.stderr.write(
            "Warning: --env-values is enabled. Values for allowlisted non-secret "
            "environment variables will be recorded in the snapshot.\n"
        )

    config = CaptureConfig(
        include_packages=bool(args.include_packages),
        env_vars=tuple(args.env_vars),
        include_env_values=bool(args.include_env_values),
        target_env=args.target_env,
        python_executable=args.python_executable,
        probe_timeout_seconds=float(args.probe_timeout),
    )
    if args.workspace is not None:
        snapshot = capture_workspace(
            args.workspace,
            ecosystems=args.ecosystems,
            capture_config=config,
            probe_timeout_seconds=float(args.probe_timeout),
        )
    else:
        snapshot = capture(config)
    snapshot.save(output_path, overwrite=bool(args.overwrite))
    sys.stdout.write(f"Snapshot saved to {output_path}\n")
    return EXIT_SUCCESS


def _handle_compare(args: argparse.Namespace) -> int:
    baseline = load_snapshot(args.baseline)
    current = load_snapshot(args.current)

    report = compare(
        baseline,
        current,
        ignore_paths=tuple(args.ignore_paths),
    )

    if args.format == "json":
        sys.stdout.write(format_comparison_json(report))
    else:
        sys.stdout.write(format_comparison_text(report))

    if report.meets_failure_threshold(
        fail_on_diff=bool(args.fail_on_diff),
        min_severity=args.min_severity,
    ):
        return EXIT_DIFF_THRESHOLD_MET

    return EXIT_SUCCESS


def _handle_inspect(args: argparse.Namespace) -> int:
    snapshot = load_snapshot(args.snapshot)
    sys.stdout.write(format_inspection_text(snapshot))
    return EXIT_SUCCESS


def _handle_export(args: argparse.Namespace) -> int:
    snapshot = load_snapshot(args.snapshot)
    specs = export_requirements(
        snapshot, include_build_tools=bool(args.include_build_tools)
    )
    content = "\n".join(specs) + ("\n" if specs else "")

    if args.output is not None:
        out_path = Path(args.output)
        write_text_atomically(
            out_path,
            content,
            overwrite=bool(args.overwrite),
            file_label="requirements file",
        )
        sys.stdout.write(
            f"Exported {len(specs)} package requirement(s) to {out_path}\n"
        )
    else:
        sys.stdout.write(content)

    return EXIT_SUCCESS


def _handle_create(args: argparse.Namespace) -> int:
    if args.snapshot is not None and args.plan is not None:
        sys.stderr.write("Error: Specify either a snapshot file or --plan, not both.\n")
        return EXIT_USAGE_ERROR
    if args.snapshot is None and args.plan is None:
        sys.stderr.write("Error: Specify either a snapshot file or --plan PATH.\n")
        return EXIT_USAGE_ERROR

    if args.plan is not None:
        plan = load_install_plan(args.plan)
        action_res = create_venv(
            plan,
            args.target,
            python_executable=args.python,
            overwrite=bool(args.overwrite),
            dry_run=bool(args.dry_run),
        )
        if args.format == "json":
            sys.stdout.write(
                format_json_envelope(
                    tool_version=PACKAGE_VERSION,
                    status="warning" if action_res.warnings else "ok",
                    data=action_res.to_dict(),
                    warnings=action_res.warnings,
                )
            )
        else:
            sys.stdout.write(format_action_result_text(action_res))
        return EXIT_SUCCESS

    snapshot = load_snapshot(args.snapshot)
    result: CreateVenvResult = create_venv(
        snapshot,
        args.target,
        python_executable=args.python,
        include_build_tools=bool(args.include_build_tools),
        overwrite=bool(args.overwrite),
        dry_run=bool(args.dry_run),
    )

    if args.format == "json":
        warnings_list = (
            [result.python_version_warning] if result.python_version_warning else []
        )
        sys.stdout.write(
            format_json_envelope(
                tool_version=PACKAGE_VERSION,
                status="warning" if warnings_list else "ok",
                data={
                    "target_dir": str(result.target_dir),
                    "python_executable": result.python_executable,
                    "venv_python": str(result.venv_python),
                    "installed_packages": list(result.installed_packages),
                    "dry_run": result.dry_run,
                },
                warnings=warnings_list,
            )
        )
        return EXIT_SUCCESS

    if result.python_version_warning:
        sys.stderr.write(f"Warning: {result.python_version_warning}\n")

    if result.dry_run:
        sys.stdout.write(
            f"[Dry Run] Would create virtual environment at '{result.target_dir}' "
            f"using '{result.python_executable}'\n"
        )
        sys.stdout.write(
            f"[Dry Run] Would install {len(result.installed_packages)} package(s)"
        )
        if result.installed_packages:
            sys.stdout.write(": " + ", ".join(result.installed_packages) + "\n")
        else:
            sys.stdout.write(".\n")
    else:
        sys.stdout.write(
            f"Created virtual environment at '{result.target_dir}' "
            f"and installed {len(result.installed_packages)} package(s).\n"
        )

    return EXIT_SUCCESS


def _handle_install(args: argparse.Namespace) -> int:
    plan = load_install_plan(args.plan)
    result = install_packages(
        args.target_env,
        plan,
        dry_run=bool(args.dry_run),
    )
    if args.format == "json":
        sys.stdout.write(
            format_json_envelope(
                tool_version=PACKAGE_VERSION,
                status="warning" if result.warnings else "ok",
                data=result.to_dict(),
                warnings=result.warnings,
            )
        )
    else:
        sys.stdout.write(format_action_result_text(result))
    return EXIT_SUCCESS


def _handle_validate(args: argparse.Namespace) -> int:
    result = validate_venv(
        args.target_env,
        expected_python_prefix=args.expected_python,
        check_dependency_consistency=bool(args.check_deps),
        verify_imports=tuple(args.verify_imports),
        timeout_seconds=float(args.timeout),
    )
    if args.format == "json":
        status = (
            "failed"
            if not result.is_valid
            else ("warning" if result.warnings else "ok")
        )
        sys.stdout.write(
            format_json_envelope(
                tool_version=PACKAGE_VERSION,
                status=status,
                data=result.to_dict(),
                warnings=result.warnings,
                errors=[issue.to_dict() for issue in result.issues],
            )
        )
    else:
        sys.stdout.write(format_validation_text(result))

    return EXIT_SUCCESS if result.is_valid else EXIT_DIFF_THRESHOLD_MET


def _handle_diagnose(args: argparse.Namespace) -> int:
    from venv_match.project import diagnose_project, inspect_project

    manifest = inspect_project(
        args.project_path,
        include_groups=args.include_groups,
    )
    if args.snapshot is not None:
        snap = load_snapshot(args.snapshot)
    elif args.target_env is not None:
        snap = capture(CaptureConfig(target_env=args.target_env))
    else:
        snap = capture()

    report = diagnose_project(
        snap,
        manifest,
        external_constraints=tuple(args.external_constraints),
        target_python=args.target_python,
        target_platform=args.target_platform,
    )

    if args.format == "json":
        status = (
            "failed" if report.has_errors else ("warning" if report.findings else "ok")
        )
        sys.stdout.write(
            format_json_envelope(
                tool_version=PACKAGE_VERSION,
                status=status,
                data=report.to_dict(),
                warnings=[
                    f.message for f in report.findings if f.severity in ("info", "low")
                ],
                errors=[
                    f.to_dict()
                    for f in report.findings
                    if f.severity in ("critical", "high")
                ],
            )
        )
    else:
        sys.stdout.write(format_project_diagnosis_text(report))

    return EXIT_DIFF_THRESHOLD_MET if report.has_errors else EXIT_SUCCESS


def _handle_detect(args: argparse.Namespace) -> int:
    detections = detect_environments(
        args.workspace_path,
        ecosystems=args.ecosystems,
    )
    if args.format == "json":
        sys.stdout.write(
            format_json_envelope(
                tool_version=PACKAGE_VERSION,
                status="ok",
                data={
                    "workspace_path": str(Path(args.workspace_path).resolve()),
                    "detected_ecosystems": [
                        d.ecosystem for d in detections if d.detected
                    ],
                    "providers": [d.to_dict() for d in detections],
                },
            )
        )
    else:
        sys.stdout.write(
            format_detections_text(detections, str(Path(args.workspace_path).resolve()))
        )
    return EXIT_SUCCESS


def _handle_capabilities(args: argparse.Namespace) -> int:
    caps = sorted(get_capabilities())
    if args.format == "json":
        sys.stdout.write(
            format_json_envelope(
                tool_version=PACKAGE_VERSION,
                status="ok",
                data={
                    "api_version": API_VERSION,
                    "tool_version": PACKAGE_VERSION,
                    "capabilities": caps,
                },
            )
        )
    else:
        sys.stdout.write(f"Venv Match {PACKAGE_VERSION} (API {API_VERSION})\n")
        sys.stdout.write("Capabilities:\n")
        for cap in caps:
            sys.stdout.write(f"  - {cap}\n")
    return EXIT_SUCCESS


def main(argv: Sequence[str] | None = None) -> int:
    """Run the venv-match CLI and return a documented exit code."""
    parser = _build_parser()
    try:
        parsed_args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else EXIT_USAGE_ERROR

    try:
        if parsed_args.command == "capture":
            return _handle_capture(parsed_args)
        if parsed_args.command == "compare":
            return _handle_compare(parsed_args)
        if parsed_args.command == "inspect":
            return _handle_inspect(parsed_args)
        if parsed_args.command == "export":
            return _handle_export(parsed_args)
        if parsed_args.command == "create":
            return _handle_create(parsed_args)
        if parsed_args.command == "install":
            return _handle_install(parsed_args)
        if parsed_args.command == "validate":
            return _handle_validate(parsed_args)
        if parsed_args.command == "diagnose":
            return _handle_diagnose(parsed_args)
        if parsed_args.command == "detect":
            return _handle_detect(parsed_args)
        if parsed_args.command == "capabilities":
            return _handle_capabilities(parsed_args)
    except UnsupportedSchemaVersionError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return EXIT_UNSUPPORTED_SCHEMA
    except SnapshotFormatError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return EXIT_SNAPSHOT_LOAD_ERROR
    except CollectionError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return EXIT_COLLECTION_OR_IO_ERROR
    except (
        ComparisonError,
        InvalidIndexUrlError,
        EnvironmentValidationError,
        MissingExtraError,
        ValueError,
    ) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return EXIT_USAGE_ERROR

    return EXIT_USAGE_ERROR
