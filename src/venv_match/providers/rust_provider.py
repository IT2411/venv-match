"""Built-in Rust / Cargo / rustup environment provider (zero-dep, read-only)."""

import re
from pathlib import Path
from typing import Any

from venv_match.providers.base import (
    ProviderDetection,
    ProviderSnapshot,
    find_executable,
    run_probe_command,
)

_RUST_MARKERS: tuple[str, ...] = (
    "Cargo.toml",
    "Cargo.lock",
    "rust-toolchain.toml",
    "rust-toolchain",
)
_CARGO_LOCK_NAME_RE = re.compile(r'^name\s*=\s*"([^"]+)"')
_CARGO_LOCK_VER_RE = re.compile(r'^version\s*=\s*"([^"]+)"')


def _parse_cargo_lock(lock_path: Path) -> dict[str, str]:
    """Statically parse crate names and versions from Cargo.lock without external TOML deps."""
    pkgs: dict[str, str] = {}
    if not lock_path.is_file():
        return pkgs
    try:
        lines = lock_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return pkgs

    in_pkg = False
    cur_name: str | None = None
    cur_ver: str | None = None
    for raw in lines:
        line = raw.strip()
        if line == "[[package]]":
            if cur_name and cur_ver:
                pkgs[cur_name] = cur_ver
            in_pkg = True
            cur_name = None
            cur_ver = None
            continue
        if in_pkg:
            m_name = _CARGO_LOCK_NAME_RE.match(line)
            if m_name:
                cur_name = m_name.group(1)
            m_ver = _CARGO_LOCK_VER_RE.match(line)
            if m_ver:
                cur_ver = m_ver.group(1)
    if cur_name and cur_ver:
        pkgs[cur_name] = cur_ver
    return dict(sorted(pkgs.items()))


class RustProvider:
    """EnvProvider for Rust / Cargo / rustup toolchains and workspaces."""

    ecosystem: str = "rust"
    display_name: str = "Rust / Cargo Environment"

    def detect(self, workspace_path: Path) -> ProviderDetection:
        root = workspace_path.resolve()
        markers = tuple(m for m in _RUST_MARKERS if (root / m).is_file())
        detected = bool(markers)
        return ProviderDetection(
            ecosystem=self.ecosystem,
            display_name=self.display_name,
            detected=detected,
            root_path=root,
            runtime_manager="rustup" if find_executable(("rustup",)) else "cargo",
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
            "rustc_version": None,
            "cargo_version": None,
            "active_toolchain": None,
        }
        errors: list[str] = []

        rustc_exe = find_executable(("rustc",))
        if rustc_exe:
            ok, out, err = run_probe_command(
                [rustc_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
            )
            if ok and out:
                runtime["rustc_version"] = out.splitlines()[0].strip()
            elif err:
                errors.append(err)

        cargo_exe = find_executable(("cargo",))
        if cargo_exe:
            ok, out, _err = run_probe_command(
                [cargo_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
            )
            if ok and out:
                runtime["cargo_version"] = out.splitlines()[0].strip()

        rustup_exe = find_executable(("rustup",))
        if rustup_exe:
            ok, out, _err = run_probe_command(
                [rustup_exe, "show", "active-toolchain"],
                cwd=root,
                timeout_seconds=timeout_seconds,
            )
            if ok and out:
                runtime["active_toolchain"] = out.splitlines()[0].strip()

        packages = _parse_cargo_lock(root / "Cargo.lock")
        metadata: dict[str, Any] = {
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
