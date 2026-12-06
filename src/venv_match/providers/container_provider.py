"""Built-in Nix devshell, Devcontainer, and Dockerfile provider (zero-dep, read-only)."""

import json
import re
from pathlib import Path
from typing import Any

from venv_match.providers.base import (
    ProviderDetection,
    ProviderSnapshot,
    find_executable,
    run_probe_command,
)

_FROM_RE = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", re.IGNORECASE)


def _extract_dockerfile_images(dockerfile: Path) -> list[str]:
    images: list[str] = []
    if not dockerfile.is_file():
        return images
    try:
        for line in dockerfile.read_text(encoding="utf-8").splitlines():
            m = _FROM_RE.match(line)
            if m:
                images.append(m.group(1))
    except OSError:
        pass
    return images


def _extract_devcontainer_image(dev_json: Path) -> str | None:
    if not dev_json.is_file():
        return None
    try:
        data = json.loads(dev_json.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("image"), str):
            return data["image"].strip() or None
    except Exception:
        return None
    return None


def _extract_nix_flake_inputs(flake_lock: Path) -> dict[str, str]:
    locked: dict[str, str] = {}
    if not flake_lock.is_file():
        return locked
    try:
        data = json.loads(flake_lock.read_text(encoding="utf-8"))
    except Exception:
        return locked
    nodes = data.get("nodes") if isinstance(data, dict) else None
    if not isinstance(nodes, dict):
        return locked
    for node_name, node_val in sorted(nodes.items()):
        if node_name == "root" or not isinstance(node_val, dict):
            continue
        lock_info = node_val.get("locked")
        if isinstance(lock_info, dict):
            rev = lock_info.get("rev") or lock_info.get("narHash")
            if isinstance(rev, str) and rev.strip():
                locked[f"nix:{node_name}"] = rev.strip()
    return dict(sorted(locked.items()))


class ContainerAndNixProvider:
    """EnvProvider for Nix devshells, Devcontainers, and Dockerfiles."""

    ecosystem: str = "container"
    display_name: str = "Container / Devcontainer / Nix Environment"

    def detect(self, workspace_path: Path) -> ProviderDetection:
        root = workspace_path.resolve()
        candidate_files = (
            "Dockerfile",
            "docker-compose.yml",
            "compose.yaml",
            ".devcontainer/devcontainer.json",
            "flake.nix",
            "flake.lock",
            "shell.nix",
            "default.nix",
        )
        markers = tuple(m for m in candidate_files if (root / m).is_file())
        manager: str | None = None
        if any(m.endswith(".nix") or m == "flake.lock" for m in markers):
            manager = "nix"
        elif markers:
            manager = "docker"
        return ProviderDetection(
            ecosystem=self.ecosystem,
            display_name=self.display_name,
            detected=bool(markers),
            root_path=root,
            runtime_manager=manager,
            markers_found=markers,
        )

    def capture(
        self,
        workspace_path: Path,
        *,
        timeout_seconds: float = 15.0,
    ) -> ProviderSnapshot:
        root = workspace_path.resolve()
        det = self.detect(root)
        runtime: dict[str, Any] = {
            "nix_version": None,
            "docker_version": None,
            "devcontainer_image": _extract_devcontainer_image(
                root / ".devcontainer" / "devcontainer.json"
            ),
            "dockerfile_base_images": _extract_dockerfile_images(root / "Dockerfile"),
        }
        errors: list[str] = []

        nix_exe = find_executable(("nix",))
        if nix_exe and any(
            m.endswith(".nix") or m == "flake.lock" for m in det.markers_found
        ):
            ok, out, _err = run_probe_command(
                [nix_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
            )
            if ok and out:
                runtime["nix_version"] = out.splitlines()[0].strip()

        docker_exe = find_executable(("docker", "podman"))
        if docker_exe and any(
            m
            in (
                "Dockerfile",
                "docker-compose.yml",
                "compose.yaml",
                ".devcontainer/devcontainer.json",
            )
            for m in det.markers_found
        ):
            ok, out, _err = run_probe_command(
                [docker_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
            )
            if ok and out:
                runtime["docker_version"] = out.splitlines()[0].strip()

        packages = _extract_nix_flake_inputs(root / "flake.lock")
        for idx, img in enumerate(runtime["dockerfile_base_images"]):
            packages[f"dockerfile:stage-{idx}"] = img
        if runtime["devcontainer_image"]:
            packages["devcontainer:image"] = str(runtime["devcontainer_image"])

        metadata: dict[str, Any] = {
            "markers_found": list(det.markers_found),
        }
        return ProviderSnapshot(
            ecosystem=self.ecosystem,
            schema_version="1.0",
            runtime=runtime,
            packages=dict(sorted(packages.items())),
            metadata=metadata,
            errors=tuple(errors),
        )
