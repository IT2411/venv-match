"""Built-in Conda / Mamba / Micromamba environment provider (zero-dep, read-only)."""

import json
import os
from pathlib import Path
from typing import Any

from venv_match.providers.base import (
    ProviderDetection,
    ProviderSnapshot,
    find_executable,
    run_probe_command,
)

_CONDA_MARKERS: tuple[str, ...] = (
    "environment.yml",
    "environment.yaml",
    "conda-lock.yml",
)


def _find_conda_prefix(workspace_path: Path) -> Path | None:
    for candidate in (
        workspace_path / ".conda",
        workspace_path / "conda-env",
        workspace_path,
    ):
        if (candidate / "conda-meta").is_dir():
            return candidate
    env_prefix = os.environ.get("CONDA_PREFIX", "").strip()
    if env_prefix:
        p = Path(env_prefix)
        if (p / "conda-meta").is_dir():
            return p
    return None


def _read_conda_meta_packages(conda_prefix: Path) -> dict[str, str]:
    """Statically parse conda-meta/*.json for exact name -> version=build records."""
    meta_dir = conda_prefix / "conda-meta"
    packages: dict[str, str] = {}
    if not meta_dir.is_dir():
        return packages
    for json_file in sorted(meta_dir.glob("*.json")):
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        name = data.get("name")
        version = data.get("version")
        build = data.get("build")
        if (
            isinstance(name, str)
            and name.strip()
            and isinstance(version, str)
            and version.strip()
        ):
            ver_str = (
                f"{version.strip()}={build.strip()}"
                if isinstance(build, str) and build.strip()
                else version.strip()
            )
            packages[name.strip().lower()] = ver_str
    return dict(sorted(packages.items()))


class CondaProvider:
    """EnvProvider for Conda, Mamba, and Micromamba environments."""

    ecosystem: str = "conda"
    display_name: str = "Conda / Mamba Environment"

    def detect(self, workspace_path: Path) -> ProviderDetection:
        root = workspace_path.resolve()
        markers = tuple(m for m in _CONDA_MARKERS if (root / m).is_file())
        conda_prefix = _find_conda_prefix(root)
        manager_exe = find_executable(("micromamba", "mamba", "conda"))
        manager_name = Path(manager_exe).stem if manager_exe else None

        detected = bool(markers or conda_prefix is not None)
        return ProviderDetection(
            ecosystem=self.ecosystem,
            display_name=self.display_name,
            detected=detected,
            root_path=root,
            runtime_manager=manager_name,
            env_path=conda_prefix,
            markers_found=markers,
        )

    def capture(
        self,
        workspace_path: Path,
        *,
        timeout_seconds: float = 15.0,
    ) -> ProviderSnapshot:
        det = self.detect(workspace_path)
        runtime: dict[str, Any] = {
            "manager": det.runtime_manager,
            "manager_version": None,
            "env_name": os.environ.get("CONDA_DEFAULT_ENV") or None,
        }
        errors: list[str] = []

        manager_exe = find_executable(("micromamba", "mamba", "conda"))
        if manager_exe:
            ok, out, err = run_probe_command(
                [manager_exe, "--version"], timeout_seconds=timeout_seconds
            )
            if ok and out:
                runtime["manager_version"] = out.splitlines()[0].strip()
            elif err:
                errors.append(err)

        packages = (
            _read_conda_meta_packages(det.env_path) if det.env_path is not None else {}
        )
        metadata: dict[str, Any] = {
            "env_path": str(det.env_path) if det.env_path else None,
            "markers_found": list(det.markers_found),
        }
        return ProviderSnapshot(
            ecosystem=self.ecosystem,
            schema_version="1.0",
            runtime=runtime,
            packages=packages,
            metadata=metadata,
            errors=tuple(errors),
        )
