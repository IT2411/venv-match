"""Built-in Node.js / JavaScript / TypeScript environment provider (zero-dep, read-only)."""

import json
from pathlib import Path
from typing import Any

from venv_match.providers.base import (
    ProviderDetection,
    ProviderSnapshot,
    find_executable,
    run_probe_command,
)

_NODE_MARKERS: tuple[str, ...] = (
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lockb",
    ".nvmrc",
    ".node-version",
)


def _detect_js_package_manager(root: Path) -> str:
    if (root / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (root / "yarn.lock").is_file():
        return "yarn"
    if (root / "bun.lockb").is_file():
        return "bun"
    return "npm"


def _read_node_modules_packages(node_modules: Path) -> dict[str, str]:
    """Read top-level installed packages (including @scope/pkg) statically from node_modules."""
    pkgs: dict[str, str] = {}
    if not node_modules.is_dir():
        return pkgs
    for entry in sorted(node_modules.iterdir()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        if entry.name.startswith("@"):
            for scoped in sorted(entry.iterdir()):
                if not scoped.is_dir():
                    continue
                _read_single_pkg_json(scoped / "package.json", pkgs)
        else:
            _read_single_pkg_json(entry / "package.json", pkgs)
    return dict(sorted(pkgs.items()))


def _read_single_pkg_json(pkg_json: Path, target: dict[str, str]) -> None:
    if not pkg_json.is_file():
        return
    try:
        data = json.loads(pkg_json.read_text(encoding="utf-8"))
    except Exception:
        return
    if not isinstance(data, dict):
        return
    name = data.get("name")
    version = data.get("version")
    if (
        isinstance(name, str)
        and name.strip()
        and isinstance(version, str)
        and version.strip()
    ):
        target[name.strip()] = version.strip()


def _read_package_lock_packages(lock_file: Path) -> dict[str, str]:
    """Fallback static parser for npm package-lock.json v2/v3 when node_modules is absent."""
    pkgs: dict[str, str] = {}
    try:
        data = json.loads(lock_file.read_text(encoding="utf-8"))
    except Exception:
        return pkgs
    if not isinstance(data, dict):
        return pkgs
    lock_pkgs = data.get("packages")
    if isinstance(lock_pkgs, dict):
        for rel_path, meta in lock_pkgs.items():
            if not isinstance(rel_path, str) or not rel_path.startswith(
                "node_modules/"
            ):
                continue
            if not isinstance(meta, dict):
                continue
            ver = meta.get("version")
            pkg_name = rel_path.removeprefix("node_modules/")
            if isinstance(ver, str) and ver.strip() and "node_modules/" not in pkg_name:
                pkgs[pkg_name] = ver.strip()
    return dict(sorted(pkgs.items()))


class NodeProvider:
    """EnvProvider for Node.js / npm / pnpm / yarn / bun workspaces."""

    ecosystem: str = "node"
    display_name: str = "Node.js Environment"

    def detect(self, workspace_path: Path) -> ProviderDetection:
        root = workspace_path.resolve()
        markers = tuple(m for m in _NODE_MARKERS if (root / m).is_file())
        node_modules = root / "node_modules"
        has_nm = node_modules.is_dir()
        detected = bool(markers or has_nm)
        return ProviderDetection(
            ecosystem=self.ecosystem,
            display_name=self.display_name,
            detected=detected,
            root_path=root,
            runtime_manager=_detect_js_package_manager(root) if detected else None,
            env_path=node_modules if has_nm else None,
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
        pm = det.runtime_manager or "npm"
        runtime: dict[str, Any] = {
            "node_version": None,
            "package_manager": pm,
            "package_manager_version": None,
        }
        errors: list[str] = []

        node_exe = find_executable(("node",))
        if node_exe:
            ok, out, err = run_probe_command(
                [node_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
            )
            if ok and out:
                runtime["node_version"] = out.lstrip("v").strip()
            elif err:
                errors.append(err)

        pm_exe = find_executable((pm,))
        if pm_exe:
            ok, out, _err = run_probe_command(
                [pm_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
            )
            if ok and out:
                runtime["package_manager_version"] = out.splitlines()[0].strip()

        version_pin: str | None = None
        for pin_file in (".nvmrc", ".node-version"):
            pf = root / pin_file
            if pf.is_file():
                try:
                    version_pin = pf.read_text(encoding="utf-8").strip() or None
                    break
                except OSError:
                    pass

        node_modules = root / "node_modules"
        if node_modules.is_dir():
            packages = _read_node_modules_packages(node_modules)
        elif (root / "package-lock.json").is_file():
            packages = _read_package_lock_packages(root / "package-lock.json")
        else:
            packages = {}

        metadata: dict[str, Any] = {
            "markers_found": list(det.markers_found),
            "version_pin": version_pin,
            "has_node_modules": node_modules.is_dir(),
        }
        return ProviderSnapshot(
            ecosystem=self.ecosystem,
            schema_version="1.0",
            runtime=runtime,
            packages=packages,
            metadata=metadata,
            errors=tuple(errors),
        )
