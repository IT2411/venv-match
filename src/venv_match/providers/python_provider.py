"""Built-in Python virtual environment provider."""

import os
from pathlib import Path
from typing import Any

from venv_match.config import CaptureConfig
from venv_match.exceptions import EnvironmentNotFoundError
from venv_match.external_probe import resolve_environment_python
from venv_match.providers.base import ProviderDetection, ProviderSnapshot
from venv_match.snapshot import capture

_PYTHON_MARKERS: tuple[str, ...] = (
    "pyproject.toml",
    "requirements.txt",
    "setup.cfg",
    "setup.py",
    "Pipfile",
    "poetry.lock",
    "uv.lock",
)
_VENV_DIR_CANDIDATES: tuple[str, ...] = (".venv", "venv", "env")


def _discover_local_venv(workspace_path: Path) -> tuple[Path | None, str | None]:
    for name in _VENV_DIR_CANDIDATES:
        candidate = workspace_path / name
        if candidate.is_dir():
            try:
                resolve_environment_python(candidate)
                return candidate, "venv"
            except EnvironmentNotFoundError:
                continue

    active_venv = os.environ.get("VIRTUAL_ENV", "").strip()
    if active_venv:
        active_path = Path(active_venv)
        try:
            resolve_environment_python(active_path)
            return active_path, "virtualenv"
        except EnvironmentNotFoundError:
            pass
    return None, None


class PythonVenvProvider:
    """Built-in EnvProvider for Python virtual environments."""

    ecosystem: str = "python_env"
    display_name: str = "Python Virtual Environment"

    def detect(self, workspace_path: Path) -> ProviderDetection:
        root = workspace_path.resolve()
        markers = tuple(m for m in _PYTHON_MARKERS if (root / m).is_file())
        env_path, manager = _discover_local_venv(root)
        if manager is None and (root / "poetry.lock").is_file():
            manager = "poetry"
        elif manager is None and (root / "uv.lock").is_file():
            manager = "uv"

        detected = bool(markers or env_path is not None)
        return ProviderDetection(
            ecosystem=self.ecosystem,
            display_name=self.display_name,
            detected=detected,
            root_path=root,
            runtime_manager=manager,
            env_path=env_path,
            markers_found=markers,
        )

    def capture(
        self,
        workspace_path: Path,
        *,
        timeout_seconds: float = 15.0,
    ) -> ProviderSnapshot:
        detection = self.detect(workspace_path)
        errors: list[str] = []

        if detection.env_path is not None:
            snap = capture(
                CaptureConfig(
                    target_env=detection.env_path,
                    include_packages=True,
                    include_platform=False,
                    include_runtime=False,
                    probe_timeout_seconds=timeout_seconds,
                )
            )
        else:
            snap = capture(
                CaptureConfig(
                    include_packages=True,
                    include_platform=False,
                    include_runtime=False,
                )
            )

        py_sec = snap.sections.get("python", {})
        pkgs: dict[str, str] = snap.sections.get("packages", {})

        runtime_info: dict[str, Any] = {
            "implementation": py_sec.get("implementation"),
            "version": py_sec.get("version"),
            "executable": py_sec.get("executable"),
            "is_venv": py_sec.get("is_venv"),
        }
        metadata: dict[str, Any] = {
            "runtime_manager": detection.runtime_manager,
            "env_path": str(detection.env_path) if detection.env_path else None,
            "markers_found": list(detection.markers_found),
        }
        return ProviderSnapshot(
            ecosystem=self.ecosystem,
            schema_version="1.0",
            runtime=runtime_info,
            packages=pkgs,
            metadata=metadata,
            errors=tuple(errors),
        )
