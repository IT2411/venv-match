"""Multi-phase InstallPlan models, strict security validators, and installer runner (FR-02)."""

import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from venv_match.config import CaptureConfig
from venv_match.exceptions import (
    DependencyInstallError,
    InvalidIndexUrlError,
    InvalidPackageSpecError,
    RuntimeNotFoundError,
    SnapshotFormatError,
    SnapshotSizeLimitError,
    SubprocessTimeoutError,
)
from venv_match.external_probe import resolve_environment_python, run_external_probe
from venv_match.schema import MAX_SNAPSHOT_BYTES, normalize_package_name

InstallerBackend = Literal["pip", "uv", "auto"]
VALID_INSTALLERS: frozenset[str] = frozenset({"pip", "uv", "auto"})

# Standard PEP 508-compatible package name + optional [extras] + optional PEP 440 specifiers
# (including local version segments like torch==2.6.0+rocm6.2) without shell metacharacters.
_PKG_NAME_ONLY_RE = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)")
_STANDARD_SPEC_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
    r"(?:\[[A-Za-z0-9._,-]+\])?"
    r"(?:\s*(?:===|==|~=|!=|<=|>=|<|>)\s*[A-Za-z0-9][A-Za-z0-9.+!_~*-]*"
    r"(?:\s*,\s*(?:===|==|~=|!=|<=|>=|<|>)\s*[A-Za-z0-9][A-Za-z0-9.+!_~*-]*)*)?$"
)
_DIRECT_URL_SPEC_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
    r"(?:\[[A-Za-z0-9._,-]+\])?\s*@\s*(https|file)://[^\s'\"`$|;&<>]+$"
)
_FORBIDDEN_SPEC_CHARS_RE = re.compile(r"[\r\n\t\x00-\x1f\x7f;|&`$\\]")
_FORBIDDEN_URL_CHARS_RE = re.compile(r"[\r\n\t\x00-\x1f\x7f;|&`$<>\\]")


def validate_package_spec(
    spec: str,
    *,
    allow_direct_urls: bool = False,
) -> str:
    """Validate a PEP 440/508 package specifier or constraint against flag/shell injection."""
    if not isinstance(spec, str) or not spec.strip():
        raise InvalidPackageSpecError(
            "Package specifier must be a non-empty string.",
            details={"spec": spec},
        )
    cleaned = spec.strip()
    if cleaned.startswith("-") or _FORBIDDEN_SPEC_CHARS_RE.search(cleaned):
        raise InvalidPackageSpecError(
            f"Unsafe package specifier rejected: '{cleaned}'.",
            details={"spec": cleaned},
        )
    if _STANDARD_SPEC_RE.match(cleaned):
        return cleaned
    if allow_direct_urls and _DIRECT_URL_SPEC_RE.match(cleaned):
        return cleaned
    raise InvalidPackageSpecError(
        f"Invalid or disallowed package specifier: '{cleaned}'.",
        details={"spec": cleaned, "allow_direct_urls": allow_direct_urls},
    )


def extract_normalized_package_name(spec: str) -> str:
    """Extract and PEP 503-normalize the distribution name from a validated specifier."""
    match = _PKG_NAME_ONLY_RE.match(spec.strip())
    if not match:
        raise InvalidPackageSpecError(
            f"Could not extract package name from specifier '{spec}'.",
            details={"spec": spec},
        )
    return normalize_package_name(match.group(1))


def validate_index_url(
    url: str,
    *,
    allow_insecure_index: bool = False,
) -> str:
    """Validate a wheel index URL or find-links location against security policy."""
    if not isinstance(url, str) or not url.strip():
        raise InvalidIndexUrlError(
            "Index URL must be a non-empty string.",
            details={"url": url},
        )
    cleaned = url.strip()
    if (
        cleaned.startswith("-")
        or any(ch.isspace() for ch in cleaned)
        or _FORBIDDEN_URL_CHARS_RE.search(cleaned)
    ):
        raise InvalidIndexUrlError(
            f"Unsafe index URL rejected: '{cleaned}'.",
            details={"url": cleaned},
        )

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()

    if parsed.username is not None or parsed.password is not None:
        raise InvalidIndexUrlError(
            "Index URLs must not contain embedded credentials (user:pass@host).",
            details={"scheme": scheme, "hostname": parsed.hostname},
        )

    if scheme == "https":
        if not parsed.netloc:
            raise InvalidIndexUrlError(
                f"HTTPS index URL is missing a host: '{cleaned}'.",
                details={"url": cleaned},
            )
        return cleaned

    if scheme in ("http", "file"):
        if not allow_insecure_index:
            raise InvalidIndexUrlError(
                f"Insecure index URL scheme '{scheme}://' is rejected by default. "
                "Set allow_insecure_index=True to permit local or non-HTTPS indexes.",
                details={"scheme": scheme, "url": cleaned},
            )
        if scheme == "http" and not parsed.netloc:
            raise InvalidIndexUrlError(
                f"HTTP index URL is missing a host: '{cleaned}'.",
                details={"url": cleaned},
            )
        if scheme == "file" and not parsed.path:
            raise InvalidIndexUrlError(
                f"File index URL is missing a path: '{cleaned}'.",
                details={"url": cleaned},
            )
        return cleaned

    raise InvalidIndexUrlError(
        f"Unsupported index URL scheme '{scheme or '<none>'}'. Only 'https://' is allowed by default.",
        details={"scheme": scheme, "url": cleaned},
    )


@dataclass(frozen=True)
class InstallPhase:
    """A single ordered installation phase within an InstallPlan."""

    name: str
    packages: tuple[str, ...]
    index_url: str | None = None
    extra_index_urls: tuple[str, ...] = ()
    find_links: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()
    no_deps: bool = False
    no_build_isolation: bool = False
    pre: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("InstallPhase 'name' must be a non-empty string.")
        object.__setattr__(self, "name", self.name.strip())
        object.__setattr__(self, "packages", tuple(self.packages))
        object.__setattr__(self, "extra_index_urls", tuple(self.extra_index_urls))
        object.__setattr__(self, "find_links", tuple(self.find_links))
        object.__setattr__(self, "constraints", tuple(self.constraints))

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "packages": list(self.packages),
            "index_url": self.index_url,
            "extra_index_urls": list(self.extra_index_urls),
            "find_links": list(self.find_links),
            "constraints": list(self.constraints),
            "no_deps": self.no_deps,
            "no_build_isolation": self.no_build_isolation,
            "pre": self.pre,
        }


@dataclass(frozen=True)
class InstallPlan:
    """Ordered, multi-phase installation plan supporting custom wheel indexes and phase locking."""

    phases: tuple[InstallPhase, ...]
    python_executable: Path | str | None = None
    installer: InstallerBackend = "pip"
    lock_earlier_phases: bool = True
    allow_insecure_index: bool = False
    allow_direct_urls: bool = False
    timeout_seconds: float = 600.0

    def __post_init__(self) -> None:
        phases_tuple = tuple(self.phases)
        object.__setattr__(self, "phases", phases_tuple)

        if self.installer not in VALID_INSTALLERS:
            raise ValueError(
                f"Invalid installer '{self.installer}'. Expected one of: {', '.join(sorted(VALID_INSTALLERS))}."
            )
        if self.timeout_seconds <= 0:
            raise ValueError("'timeout_seconds' must be a positive number.")

        seen_names: set[str] = set()
        for phase in phases_tuple:
            if not isinstance(phase, InstallPhase):
                raise ValueError(
                    "All entries in 'phases' must be InstallPhase objects."
                )
            if phase.name in seen_names:
                raise ValueError(f"Duplicate InstallPhase name: '{phase.name}'.")
            seen_names.add(phase.name)

            for pkg in phase.packages:
                validate_package_spec(pkg, allow_direct_urls=self.allow_direct_urls)
            for constraint in phase.constraints:
                validate_package_spec(
                    constraint, allow_direct_urls=self.allow_direct_urls
                )
            if phase.index_url is not None:
                validate_index_url(
                    phase.index_url,
                    allow_insecure_index=self.allow_insecure_index,
                )
            for extra_url in phase.extra_index_urls:
                validate_index_url(
                    extra_url,
                    allow_insecure_index=self.allow_insecure_index,
                )
            for link_url in phase.find_links:
                validate_index_url(
                    link_url,
                    allow_insecure_index=self.allow_insecure_index,
                )

    def to_dict(self) -> dict[str, Any]:
        return {
            "phases": [p.to_dict() for p in self.phases],
            "python_executable": (
                str(self.python_executable)
                if self.python_executable is not None
                else None
            ),
            "installer": self.installer,
            "lock_earlier_phases": self.lock_earlier_phases,
            "allow_insecure_index": self.allow_insecure_index,
            "allow_direct_urls": self.allow_direct_urls,
            "timeout_seconds": self.timeout_seconds,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "InstallPlan":
        if not isinstance(data, Mapping):
            raise SnapshotFormatError("InstallPlan JSON root must be an object.")
        raw_phases = data.get("phases")
        if not isinstance(raw_phases, list):
            raise SnapshotFormatError("InstallPlan 'phases' must be a list.")

        phases: list[InstallPhase] = []
        for idx, item in enumerate(raw_phases):
            if not isinstance(item, Mapping):
                raise SnapshotFormatError(
                    f"InstallPlan 'phases[{idx}]' must be an object."
                )
            name = item.get("name")
            packages = item.get("packages", [])
            if not isinstance(name, str) or not name.strip():
                raise SnapshotFormatError(
                    f"InstallPlan 'phases[{idx}].name' must be a non-empty string."
                )
            if not isinstance(packages, list) or any(
                not isinstance(p, str) for p in packages
            ):
                raise SnapshotFormatError(
                    f"InstallPlan 'phases[{idx}].packages' must be a list of strings."
                )
            extra_urls = item.get("extra_index_urls", [])
            find_links = item.get("find_links", [])
            constraints = item.get("constraints", [])
            for field_label, field_val in (
                ("extra_index_urls", extra_urls),
                ("find_links", find_links),
                ("constraints", constraints),
            ):
                if not isinstance(field_val, list) or any(
                    not isinstance(v, str) for v in field_val
                ):
                    raise SnapshotFormatError(
                        f"InstallPlan 'phases[{idx}].{field_label}' must be a list of strings."
                    )
            index_url = item.get("index_url")
            if index_url is not None and not isinstance(index_url, str):
                raise SnapshotFormatError(
                    f"InstallPlan 'phases[{idx}].index_url' must be a string or null."
                )
            phases.append(
                InstallPhase(
                    name=name,
                    packages=tuple(packages),
                    index_url=index_url,
                    extra_index_urls=tuple(extra_urls),
                    find_links=tuple(find_links),
                    constraints=tuple(constraints),
                    no_deps=bool(item.get("no_deps", False)),
                    no_build_isolation=bool(item.get("no_build_isolation", False)),
                    pre=bool(item.get("pre", False)),
                )
            )

        installer_raw = data.get("installer", "pip")
        if installer_raw not in VALID_INSTALLERS:
            raise SnapshotFormatError(
                f"Invalid InstallPlan 'installer': '{installer_raw}'."
            )
        installer_val: InstallerBackend = installer_raw

        timeout_raw = data.get("timeout_seconds", 600.0)
        if not isinstance(timeout_raw, (int, float)) or isinstance(timeout_raw, bool):
            raise SnapshotFormatError("InstallPlan 'timeout_seconds' must be a number.")

        py_exe_raw = data.get("python_executable")
        if py_exe_raw is not None and not isinstance(py_exe_raw, str):
            raise SnapshotFormatError(
                "InstallPlan 'python_executable' must be a string or null."
            )

        try:
            return cls(
                phases=tuple(phases),
                python_executable=py_exe_raw,
                installer=installer_val,
                lock_earlier_phases=bool(data.get("lock_earlier_phases", True)),
                allow_insecure_index=bool(data.get("allow_insecure_index", False)),
                allow_direct_urls=bool(data.get("allow_direct_urls", False)),
                timeout_seconds=float(timeout_raw),
            )
        except ValueError as exc:
            raise SnapshotFormatError(str(exc)) from exc


def load_install_plan(path: str | Path) -> InstallPlan:
    """Load and validate an InstallPlan from a UTF-8 JSON file on disk."""
    source = Path(path)
    try:
        stat = source.stat()
        if stat.st_size > MAX_SNAPSHOT_BYTES:
            raise SnapshotSizeLimitError(
                f"InstallPlan file '{source}' ({stat.st_size} bytes) exceeds maximum allowed "
                f"size of {MAX_SNAPSHOT_BYTES} bytes.",
                details={
                    "path": str(source),
                    "size_bytes": stat.st_size,
                    "max_bytes": MAX_SNAPSHOT_BYTES,
                },
            )
        raw_json = source.read_text(encoding="utf-8")
    except SnapshotFormatError:
        raise
    except OSError as exc:
        raise SnapshotFormatError(
            f"Could not read InstallPlan file '{source}': {exc}",
            details={"path": str(source)},
        ) from exc

    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise SnapshotFormatError(
            f"Invalid JSON in InstallPlan at line {exc.lineno}, column {exc.colno}."
        ) from exc

    return InstallPlan.from_dict(parsed)


@dataclass(frozen=True)
class PhaseExecutionResult:
    """Execution record for a single InstallPhase."""

    name: str
    command: tuple[str, ...]
    packages: tuple[str, ...]
    applied_constraints: tuple[str, ...]
    executed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "command": list(self.command),
            "packages": list(self.packages),
            "applied_constraints": list(self.applied_constraints),
            "executed": self.executed,
        }


@dataclass(frozen=True)
class VenvActionResult:
    """Structured result for multi-phase create_venv() and install_packages() actions."""

    target_dir: Path
    venv_python: Path
    installer_used: Literal["pip", "uv"]
    phases: tuple[PhaseExecutionResult, ...]
    warnings: tuple[str, ...]
    dry_run: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_dir": str(self.target_dir),
            "venv_python": str(self.venv_python),
            "installer_used": self.installer_used,
            "phases": [p.to_dict() for p in self.phases],
            "warnings": list(self.warnings),
            "dry_run": self.dry_run,
        }


def resolve_installer_backend(
    requested: InstallerBackend,
) -> tuple[Literal["pip", "uv"], str | None]:
    """Resolve the active installer backend ('pip' or 'uv') and optional uv binary path."""
    if requested == "pip":
        return "pip", None

    uv_path = shutil.which("uv")
    if requested == "uv":
        if uv_path is None:
            raise RuntimeNotFoundError(
                "Requested installer backend 'uv' was not found on PATH.",
                details={"installer": "uv"},
            )
        return "uv", uv_path

    # requested == "auto"
    if uv_path is not None:
        return "uv", uv_path
    return "pip", None


def build_phase_command(
    *,
    backend: Literal["pip", "uv"],
    uv_binary: str | None,
    venv_python: Path,
    phase: InstallPhase,
    constraints_file: Path | None = None,
) -> list[str]:
    """Construct a safe, shell-free argv list for executing a single InstallPhase."""
    cmd: list[str]
    if backend == "uv":
        assert uv_binary is not None
        cmd = [uv_binary, "pip", "install", "--python", str(venv_python)]
    else:
        cmd = [
            str(venv_python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
        ]

    if phase.index_url is not None:
        cmd.extend(["--index-url", phase.index_url])
    for extra_url in phase.extra_index_urls:
        cmd.extend(["--extra-index-url", extra_url])
    for link_url in phase.find_links:
        cmd.extend(["--find-links", link_url])
    if constraints_file is not None:
        cmd.extend(["--constraint", str(constraints_file)])
    if phase.no_deps:
        cmd.append("--no-deps")
    if phase.no_build_isolation:
        cmd.append("--no-build-isolation")
    if phase.pre:
        if backend == "uv":
            cmd.append("--prerelease=allow")
        else:
            cmd.append("--pre")

    if backend == "pip":
        cmd.append("--")
    cmd.extend(phase.packages)
    return cmd


def _capture_installed_packages_map(
    venv_python: Path,
    timeout_seconds: float,
) -> dict[str, str]:
    """Query installed distribution versions inside venv_python via isolated read-only probe."""
    probe_cfg = CaptureConfig(
        python_executable=venv_python,
        include_packages=True,
        include_platform=False,
        include_runtime=False,
        probe_timeout_seconds=min(timeout_seconds, 60.0),
    )
    sections, _completed, _errors = run_external_probe(probe_cfg)
    raw_pkgs = sections.get("packages", {})
    return dict(raw_pkgs) if isinstance(raw_pkgs, dict) else {}


def execute_install_plan(
    *,
    target_dir: Path,
    venv_python: Path,
    plan: InstallPlan,
    dry_run: bool = False,
    warnings: tuple[str, ...] = (),
) -> VenvActionResult:
    """Execute (or dry-run) an ordered InstallPlan against a resolved virtual environment."""
    backend, uv_binary = resolve_installer_backend(plan.installer)
    completed_results: list[PhaseExecutionResult] = []
    locked_pins: dict[str, str] = {}

    for phase in plan.phases:
        if not phase.packages:
            completed_results.append(
                PhaseExecutionResult(
                    name=phase.name,
                    command=(),
                    packages=(),
                    applied_constraints=(),
                    executed=not dry_run,
                )
            )
            continue

        # Combine locked pins from earlier phases with this phase's explicit constraints
        combined_constraints: list[str] = []
        if plan.lock_earlier_phases and locked_pins:
            for pkg_name in sorted(locked_pins.keys()):
                combined_constraints.append(f"{pkg_name}=={locked_pins[pkg_name]}")
        combined_constraints.extend(phase.constraints)

        if dry_run:
            placeholder_c = (
                Path("<generated-constraints.txt>") if combined_constraints else None
            )
            cmd = build_phase_command(
                backend=backend,
                uv_binary=uv_binary,
                venv_python=venv_python,
                phase=phase,
                constraints_file=placeholder_c,
            )
            completed_results.append(
                PhaseExecutionResult(
                    name=phase.name,
                    command=tuple(cmd),
                    packages=phase.packages,
                    applied_constraints=tuple(combined_constraints),
                    executed=False,
                )
            )
            continue

        with tempfile.TemporaryDirectory(prefix="venv-match-phase-") as tmp_dir:
            constraints_path: Path | None = None
            if combined_constraints:
                constraints_path = Path(tmp_dir) / "constraints.txt"
                constraints_path.write_text(
                    "\n".join(combined_constraints) + "\n",
                    encoding="utf-8",
                    newline="\n",
                )

            cmd = build_phase_command(
                backend=backend,
                uv_binary=uv_binary,
                venv_python=venv_python,
                phase=phase,
                constraints_file=constraints_path,
            )

            try:
                subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=plan.timeout_seconds,
                )
            except subprocess.TimeoutExpired as exc:
                raise SubprocessTimeoutError(
                    f"Install phase '{phase.name}' timed out after {plan.timeout_seconds}s.",
                    details={
                        "target_dir": str(target_dir),
                        "failed_phase": phase.name,
                        "completed_phases": [r.name for r in completed_results],
                        "timeout_seconds": plan.timeout_seconds,
                    },
                ) from exc
            except subprocess.CalledProcessError as exc:
                stderr_excerpt = (exc.stderr or "").strip()[:1000]
                stdout_excerpt = (exc.stdout or "").strip()[:500]
                raise DependencyInstallError(
                    f"Install phase '{phase.name}' failed with exit code {exc.returncode}: "
                    f"{stderr_excerpt or stdout_excerpt or 'installer returned non-zero status'}",
                    details={
                        "target_dir": str(target_dir),
                        "failed_phase": phase.name,
                        "completed_phases": [r.name for r in completed_results],
                        "returncode": exc.returncode,
                        "stderr_excerpt": stderr_excerpt,
                        "stdout_excerpt": stdout_excerpt,
                    },
                ) from exc
            except OSError as exc:
                raise DependencyInstallError(
                    f"Failed to launch installer '{backend}' for phase '{phase.name}': {exc}",
                    details={
                        "target_dir": str(target_dir),
                        "failed_phase": phase.name,
                        "completed_phases": [r.name for r in completed_results],
                    },
                ) from exc

        completed_results.append(
            PhaseExecutionResult(
                name=phase.name,
                command=tuple(cmd),
                packages=phase.packages,
                applied_constraints=tuple(combined_constraints),
                executed=True,
            )
        )

        # Lock exact resolved versions of packages from this phase for subsequent phases
        if plan.lock_earlier_phases and len(completed_results) < len(plan.phases):
            installed_now = _capture_installed_packages_map(
                venv_python, plan.timeout_seconds
            )
            phase_pkg_names = {
                extract_normalized_package_name(spec) for spec in phase.packages
            }
            for pkg_name in phase_pkg_names:
                if pkg_name in installed_now:
                    locked_pins[pkg_name] = installed_now[pkg_name]

    return VenvActionResult(
        target_dir=target_dir,
        venv_python=venv_python,
        installer_used=backend,
        phases=tuple(completed_results),
        warnings=warnings,
        dry_run=dry_run,
    )


def install_packages(
    target_env: Path | str,
    plan: InstallPlan,
    *,
    dry_run: bool = False,
) -> VenvActionResult:
    """Install packages from a multi-phase InstallPlan into an existing virtual environment."""
    if not isinstance(plan, InstallPlan):
        raise ValueError("Expected an InstallPlan instance.")
    target_dir = Path(target_env)
    venv_python = resolve_environment_python(target_dir)
    return execute_install_plan(
        target_dir=target_dir,
        venv_python=venv_python,
        plan=plan,
        dry_run=dry_run,
    )
