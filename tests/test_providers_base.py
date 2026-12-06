"""Unit and integration tests for Phase 18 EnvProvider protocol and ProviderRegistry."""

import venv
from pathlib import Path

import pytest

from venv_match import (
    CaptureConfig,
    CollectionError,
    EnvProvider,
    ProviderDetection,
    ProviderRegistry,
    ProviderSnapshot,
    capture_workspace,
    compare,
    detect_environments,
    has_capability,
)


class _DummyLangProvider:
    ecosystem = "dummy_lang"
    display_name = "Dummy Language"

    def __init__(self, version: str = "1.0.0") -> None:
        self._version = version

    def detect(self, workspace_path: Path) -> ProviderDetection:
        marker = workspace_path / "dummy.toml"
        return ProviderDetection(
            ecosystem=self.ecosystem,
            display_name=self.display_name,
            detected=marker.is_file(),
            root_path=workspace_path.resolve(),
            runtime_manager="dummyup",
            markers_found=("dummy.toml",) if marker.is_file() else (),
        )

    def capture(
        self,
        workspace_path: Path,
        *,
        timeout_seconds: float = 15.0,
    ) -> ProviderSnapshot:
        _ = timeout_seconds
        return ProviderSnapshot(
            ecosystem=self.ecosystem,
            schema_version="1.0",
            runtime={"version": self._version},
            packages={"core-lib": "2.3.4"},
            metadata={"root": str(workspace_path.resolve())},
        )


def test_workspace_providers_capability_enabled() -> None:
    assert has_capability("workspace_providers") is True


def test_custom_provider_registration_detection_and_diffing(tmp_path: Path) -> None:
    (tmp_path / "dummy.toml").write_text("version = 1\n", encoding="utf-8")

    reg_a = ProviderRegistry()
    provider_a = _DummyLangProvider(version="1.0.0")
    assert isinstance(provider_a, EnvProvider)
    reg_a.register(provider_a)

    with pytest.raises(ValueError, match="already registered"):
        reg_a.register(provider_a)

    with pytest.raises(CollectionError, match="Unknown ecosystem provider"):
        reg_a.get("nonexistent_lang")

    snap_a = reg_a.capture_workspace(
        tmp_path,
        capture_config=CaptureConfig(include_packages=False),
    )
    assert snap_a.schema_version == "1.1"
    assert snap_a.extensions["dummy_lang"]["runtime"]["version"] == "1.0.0"

    reg_b = ProviderRegistry()
    reg_b.register(_DummyLangProvider(version="2.0.0"))
    snap_b = reg_b.capture_workspace(
        tmp_path,
        capture_config=CaptureConfig(include_packages=False),
    )

    report = compare(snap_a, snap_b)
    by_path = {d.path: d for d in report.differences}
    assert by_path["extensions.dummy_lang.runtime.version"].change_type == "changed"
    assert by_path["extensions.dummy_lang.runtime.version"].baseline == "1.0.0"
    assert by_path["extensions.dummy_lang.runtime.version"].current == "2.0.0"


def test_python_provider_auto_detects_local_venv_in_workspace(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="demo"\n', encoding="utf-8"
    )
    venv_dir = tmp_path / ".venv"
    venv.EnvBuilder(with_pip=False).create(venv_dir)

    detections = detect_environments(tmp_path)
    py_det = next(d for d in detections if d.ecosystem == "python_env")
    assert py_det.detected is True
    assert py_det.env_path is not None
    assert py_det.env_path.resolve() == venv_dir.resolve()
    assert "pyproject.toml" in py_det.markers_found

    ws_snap = capture_workspace(
        tmp_path,
        ecosystems=["python_env"],
        capture_config=CaptureConfig(include_packages=False),
    )
    assert ws_snap.schema_version == "1.1"
    assert ws_snap.extensions["python_env"]["runtime"]["is_venv"] is True
