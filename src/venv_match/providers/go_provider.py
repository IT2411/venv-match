"""Built-in Go toolchain and module environment provider (zero-dep, read-only)."""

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

_GO_MARKERS: tuple[str, ...] = ("go.mod", "go.sum", "go.work")
_GO_DIRECTIVE_RE = re.compile(r"^go\s+([0-9.]+)")
_GO_REQ_LINE_RE = re.compile(r"^([^\s/]+(?:/[^\s]+)+)\s+(v[^\s]+)")


def _parse_go_mod(go_mod: Path) -> tuple[str | None, dict[str, str]]:
    """Statically parse go version directive and module requirements from go.mod."""
    go_directive: str | None = None
    deps: dict[str, str] = {}
    if not go_mod.is_file():
        return go_directive, deps
    try:
        lines = go_mod.read_text(encoding="utf-8").splitlines()
    except OSError:
        return go_directive, deps

    in_require_block = False
    for raw in lines:
        line = raw.split("//", 1)[0].strip()
        if not line:
            continue
        m_go = _GO_DIRECTIVE_RE.match(line)
        if m_go:
            go_directive = m_go.group(1)
            continue
        if line.startswith("require ("):
            in_require_block = True
            continue
        if in_require_block and line == ")":
            in_require_block = False
            continue
        if line.startswith("require "):
            rest = line.removeprefix("require ").strip()
            m_req = _GO_REQ_LINE_RE.match(rest)
            if m_req:
                deps[m_req.group(1)] = m_req.group(2)
        elif in_require_block:
            m_req = _GO_REQ_LINE_RE.match(line)
            if m_req:
                deps[m_req.group(1)] = m_req.group(2)

    return go_directive, dict(sorted(deps.items()))


class GoProvider:
    """EnvProvider for Go toolchains and go.mod workspaces."""

    ecosystem: str = "go"
    display_name: str = "Go Environment"

    def detect(self, workspace_path: Path) -> ProviderDetection:
        root = workspace_path.resolve()
        markers = tuple(m for m in _GO_MARKERS if (root / m).is_file())
        return ProviderDetection(
            ecosystem=self.ecosystem,
            display_name=self.display_name,
            detected=bool(markers),
            root_path=root,
            runtime_manager="go" if find_executable(("go",)) else None,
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
        go_directive, packages = _parse_go_mod(root / "go.mod")

        runtime: dict[str, Any] = {
            "go_version": None,
            "goos": None,
            "goarch": None,
            "gotoolchain": None,
        }
        errors: list[str] = []

        go_exe = find_executable(("go",))
        if go_exe:
            ok, out, err = run_probe_command(
                [go_exe, "env", "-json", "GOVERSION", "GOOS", "GOARCH", "GOTOOLCHAIN"],
                cwd=root,
                timeout_seconds=timeout_seconds,
            )
            if ok and out:
                try:
                    env_data = json.loads(out)
                    if isinstance(env_data, dict):
                        runtime["go_version"] = env_data.get("GOVERSION") or None
                        runtime["goos"] = env_data.get("GOOS") or None
                        runtime["goarch"] = env_data.get("GOARCH") or None
                        runtime["gotoolchain"] = env_data.get("GOTOOLCHAIN") or None
                except json.JSONDecodeError as exc:
                    errors.append(f"Failed to parse 'go env -json': {exc}")
            elif err:
                errors.append(err)

        metadata: dict[str, Any] = {
            "markers_found": list(det.markers_found),
            "go_mod_version": go_directive,
        }
        return ProviderSnapshot(
            ecosystem=self.ecosystem,
            schema_version="1.0",
            runtime=runtime,
            packages=packages,
            metadata=metadata,
            errors=tuple(errors),
        )
