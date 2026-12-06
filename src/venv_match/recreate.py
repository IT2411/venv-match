"""Safe virtual environment creation and requirements export from a Snapshot or InstallPlan."""

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import overload

from venv_match.exceptions import (
    CollectionError,
    DependencyInstallError,
    InvalidPackageSpecError,
    SnapshotFormatError,
    SubprocessTimeoutError,
    VenvCreationError,
)
from venv_match.install_plan import (
    InstallPlan,
    VenvActionResult,
    execute_install_plan,
)
from venv_match.snapshot import Snapshot

DEFAULT_EXCLUDED_PACKAGES: frozenset[str] = frozenset(
    {"pip", "setuptools", "wheel", "distribute"}
)
DEFAULT_SUBPROCESS_TIMEOUT_SECONDS = 300

_SAFE_PKG_NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9._-]*[a-z0-9])?$")
_SAFE_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+!_~-]*$")


@dataclass(frozen=True)
class CreateVenvResult:
    """Result details from creating or dry-running a virtual environment from a snapshot."""

    target_dir: Path
    python_executable: str
    venv_python: Path
    installed_packages: tuple[str, ...]
    python_version_warning: str | None
    dry_run: bool


def _validate_safe_package_spec(name: str, version: str) -> str:
    """Ensure package name and version cannot inject flags or shell/pip options."""
    if (
        not _SAFE_PKG_NAME_RE.match(name)
        or name.startswith("-")
        or not _SAFE_VERSION_RE.match(version)
        or version.startswith("-")
    ):
        raise InvalidPackageSpecError(
            f"Unsafe or invalid package specification in snapshot: '{name}=={version}'.",
            details={"package": name, "version": version},
        )
    return f"{name}=={version}"


def export_requirements(
    snapshot: Snapshot,
    *,
    include_build_tools: bool = False,
) -> list[str]:
    """Return a deterministic list of 'package==version' requirement specifiers."""
    if not isinstance(snapshot, Snapshot):
        raise SnapshotFormatError("Expected a validated Snapshot instance.")

    sections = snapshot.sections
    if "packages" not in snapshot.completed_sections or "packages" not in sections:
        raise SnapshotFormatError(
            "Snapshot does not contain a collected 'packages' section."
        )

    raw_packages: dict[str, str] = sections["packages"]
    specs: list[str] = []
    for pkg_name in sorted(raw_packages.keys()):
        if not include_build_tools and pkg_name in DEFAULT_EXCLUDED_PACKAGES:
            continue
        pkg_version = raw_packages[pkg_name]
        specs.append(_validate_safe_package_spec(pkg_name, pkg_version))

    return specs


def _resolve_venv_python_path(target_dir: Path) -> Path:
    if os.name == "nt":
        return target_dir / "Scripts" / "python.exe"
    return target_dir / "bin" / "python"


def _query_interpreter_version(python_bin: str) -> str | None:
    try:
        res = subprocess.run(
            [
                python_bin,
                "-c",
                "import platform; print(platform.python_version())",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
        return res.stdout.strip() or None
    except Exception:
        return None


def _cleanup_partial_venv(target: Path) -> None:
    if target.exists() and target.is_dir():
        try:
            shutil.rmtree(target)
        except OSError:
            pass


def _create_base_venv(
    *,
    py_exe: str,
    target: Path,
    overwrite: bool,
    timeout: float,
) -> Path:
    if target.exists() and overwrite:
        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        except OSError as exc:
            raise VenvCreationError(
                f"Failed to remove existing target '{target}': {exc}",
                details={"target_dir": str(target)},
            ) from exc

    try:
        subprocess.run(
            [py_exe, "-m", "venv", str(target)],
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        _cleanup_partial_venv(target)
        raise SubprocessTimeoutError(
            f"Timed out while creating virtual environment at '{target}'.",
            details={"target_dir": str(target), "timeout_seconds": timeout},
        ) from exc
    except subprocess.CalledProcessError as exc:
        _cleanup_partial_venv(target)
        stderr_msg = (exc.stderr or "").strip()
        raise VenvCreationError(
            f"Failed to create virtual environment at '{target}': {stderr_msg or exc}",
            details={"target_dir": str(target), "returncode": exc.returncode},
        ) from exc
    except OSError as exc:
        _cleanup_partial_venv(target)
        raise VenvCreationError(
            f"Failed to execute Python interpreter '{py_exe}': {exc}",
            details={"python_executable": py_exe},
        ) from exc

    venv_python = _resolve_venv_python_path(target)
    if not venv_python.exists():
        _cleanup_partial_venv(target)
        raise VenvCreationError(
            f"Virtual environment created at '{target}', but interpreter '{venv_python}' was not found.",
            details={"target_dir": str(target), "expected_python": str(venv_python)},
        )
    return venv_python


@overload
def create_venv(
    snapshot: Snapshot,
    target_dir: str | Path = ".venv",
    *,
    python_executable: str | Path | None = None,
    include_build_tools: bool = False,
    overwrite: bool = False,
    dry_run: bool = False,
    timeout: float = DEFAULT_SUBPROCESS_TIMEOUT_SECONDS,
) -> CreateVenvResult: ...


@overload
def create_venv(
    snapshot: InstallPlan,
    target_dir: str | Path = ".venv",
    *,
    python_executable: str | Path | None = None,
    include_build_tools: bool = False,
    overwrite: bool = False,
    dry_run: bool = False,
    timeout: float = DEFAULT_SUBPROCESS_TIMEOUT_SECONDS,
) -> VenvActionResult: ...


def create_venv(
    snapshot: Snapshot | InstallPlan,
    target_dir: str | Path = ".venv",
    *,
    python_executable: str | Path | None = None,
    include_build_tools: bool = False,
    overwrite: bool = False,
    dry_run: bool = False,
    timeout: float = DEFAULT_SUBPROCESS_TIMEOUT_SECONDS,
) -> CreateVenvResult | VenvActionResult:
    """Create a virtual environment and install packages from a Snapshot or InstallPlan."""
    target = Path(target_dir)

    if isinstance(snapshot, InstallPlan):
        return _create_venv_from_plan(
            plan=snapshot,
            target=target,
            python_executable=python_executable,
            overwrite=overwrite,
            dry_run=dry_run,
        )

    specs = export_requirements(snapshot, include_build_tools=include_build_tools)
    py_exe = str(python_executable) if python_executable is not None else sys.executable

    if target.exists() and not overwrite:
        raise CollectionError(
            f"Refusing to overwrite existing directory '{target}'. "
            "Pass overwrite=True or --overwrite to replace it.",
            details={"target_dir": str(target)},
        )

    snap_py_ver = str(snapshot.sections.get("python", {}).get("version", ""))
    local_py_ver = _query_interpreter_version(py_exe)
    version_warning: str | None = None
    if snap_py_ver and local_py_ver and snap_py_ver != local_py_ver:
        version_warning = (
            f"Snapshot was captured with Python {snap_py_ver}, "
            f"but target environment uses Python {local_py_ver}."
        )

    venv_python = _resolve_venv_python_path(target)

    if dry_run:
        return CreateVenvResult(
            target_dir=target,
            python_executable=py_exe,
            venv_python=venv_python,
            installed_packages=tuple(specs),
            python_version_warning=version_warning,
            dry_run=True,
        )

    venv_python = _create_base_venv(
        py_exe=py_exe,
        target=target,
        overwrite=overwrite,
        timeout=timeout,
    )

    if specs:
        try:
            subprocess.run(
                [
                    str(venv_python),
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "--",
                    *specs,
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            _cleanup_partial_venv(target)
            raise SubprocessTimeoutError(
                f"Timed out while installing packages into '{target}'.",
                details={"target_dir": str(target), "timeout_seconds": timeout},
            ) from exc
        except subprocess.CalledProcessError as exc:
            _cleanup_partial_venv(target)
            stderr_msg = (exc.stderr or "").strip()
            raise DependencyInstallError(
                f"Failed to install packages into '{target}': {stderr_msg or exc}",
                details={"target_dir": str(target), "returncode": exc.returncode},
            ) from exc

    return CreateVenvResult(
        target_dir=target,
        python_executable=py_exe,
        venv_python=venv_python,
        installed_packages=tuple(specs),
        python_version_warning=version_warning,
        dry_run=False,
    )


def _create_venv_from_plan(
    *,
    plan: InstallPlan,
    target: Path,
    python_executable: str | Path | None,
    overwrite: bool,
    dry_run: bool,
) -> VenvActionResult:
    if target.exists() and not overwrite:
        raise CollectionError(
            f"Refusing to overwrite existing directory '{target}'. "
            "Pass overwrite=True or --overwrite to replace it.",
            details={"target_dir": str(target)},
        )

    chosen_py = (
        str(python_executable)
        if python_executable is not None
        else (
            str(plan.python_executable)
            if plan.python_executable is not None
            else sys.executable
        )
    )
    venv_python = _resolve_venv_python_path(target)

    if dry_run:
        return execute_install_plan(
            target_dir=target,
            venv_python=venv_python,
            plan=plan,
            dry_run=True,
        )

    venv_python = _create_base_venv(
        py_exe=chosen_py,
        target=target,
        overwrite=overwrite,
        timeout=plan.timeout_seconds,
    )

    try:
        return execute_install_plan(
            target_dir=target,
            venv_python=venv_python,
            plan=plan,
            dry_run=False,
        )
    except Exception:
        _cleanup_partial_venv(target)
        raise
