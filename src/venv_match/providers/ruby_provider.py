"""Built-in Ruby / Bundler / rbenv environment provider (zero-dep, read-only)."""

import re
from pathlib import Path
from typing import Any

from venv_match.providers.base import (
    ProviderDetection,
    ProviderSnapshot,
    find_executable,
    run_probe_command,
)

_RUBY_MARKERS: tuple[str, ...] = ("Gemfile", "Gemfile.lock", ".ruby-version", ".rvmrc")
_GEM_SPEC_RE = re.compile(r"^    ([A-Za-z0-9._-]+) \(([^)]+)\)$")


def _parse_gemfile_lock(lock_path: Path) -> dict[str, str]:
    """Statically parse pinned gem specs from Gemfile.lock."""
    gems: dict[str, str] = {}
    if not lock_path.is_file():
        return gems
    try:
        lines = lock_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return gems

    in_specs = False
    for line in lines:
        if line == "  specs:":
            in_specs = True
            continue
        if in_specs:
            if not line.startswith("    "):
                in_specs = False
                continue
            m = _GEM_SPEC_RE.match(line)
            if m:
                gems[m.group(1)] = m.group(2)
    return dict(sorted(gems.items()))


class RubyProvider:
    """EnvProvider for Ruby / Bundler / rbenv workspaces."""

    ecosystem: str = "ruby"
    display_name: str = "Ruby / Bundler Environment"

    def detect(self, workspace_path: Path) -> ProviderDetection:
        root = workspace_path.resolve()
        markers = tuple(m for m in _RUBY_MARKERS if (root / m).is_file())
        manager = (
            "rbenv"
            if find_executable(("rbenv",))
            else ("bundler" if find_executable(("bundle",)) else None)
        )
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
            "ruby_version": None,
            "bundler_version": None,
        }
        errors: list[str] = []

        ruby_exe = find_executable(("ruby",))
        if ruby_exe:
            ok, out, err = run_probe_command(
                [ruby_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
            )
            if ok and out:
                runtime["ruby_version"] = out.splitlines()[0].strip()
            elif err:
                errors.append(err)

        bundle_exe = find_executable(("bundle",))
        if bundle_exe:
            ok, out, _err = run_probe_command(
                [bundle_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
            )
            if ok and out:
                runtime["bundler_version"] = out.splitlines()[0].strip()

        version_pin: str | None = None
        pin_file = root / ".ruby-version"
        if pin_file.is_file():
            try:
                version_pin = pin_file.read_text(encoding="utf-8").strip() or None
            except OSError:
                pass

        packages = _parse_gemfile_lock(root / "Gemfile.lock")
        metadata: dict[str, Any] = {
            "markers_found": list(det.markers_found),
            "version_pin": version_pin,
        }
        return ProviderSnapshot(
            ecosystem=self.ecosystem,
            schema_version="1.0",
            runtime=runtime,
            packages=packages,
            metadata=metadata,
            errors=tuple(errors),
        )
