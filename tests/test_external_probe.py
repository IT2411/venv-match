"""Unit, integration, and security tests for Phase 13 external environment capture (FR-01)."""

import subprocess
import sys
import venv
from pathlib import Path
from unittest.mock import patch

import pytest

from venv_match import (
    CaptureConfig,
    EnvironmentNotFoundError,
    SubprocessTimeoutError,
    capture,
)


def test_capture_config_rejects_both_target_env_and_python_executable() -> None:
    with pytest.raises(ValueError, match="cannot specify both"):
        CaptureConfig(target_env=".venv", python_executable=sys.executable)


def test_capture_config_rejects_non_positive_timeout() -> None:
    with pytest.raises(ValueError, match="probe_timeout_seconds"):
        CaptureConfig(probe_timeout_seconds=0)


def test_external_capture_missing_target_env_raises_environment_not_found(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "does-not-exist"
    with pytest.raises(EnvironmentNotFoundError, match="not found"):
        capture(CaptureConfig(target_env=missing))


def test_external_capture_empty_dir_raises_environment_not_found(
    tmp_path: Path,
) -> None:
    empty_dir = tmp_path / "not-a-venv"
    empty_dir.mkdir()
    with pytest.raises(EnvironmentNotFoundError, match="No executable Python"):
        capture(CaptureConfig(target_env=empty_dir))


def test_external_capture_timeout_raises_subprocess_timeout_error() -> None:
    with patch(
        "venv_match.external_probe.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd=["python"], timeout=1.0),
    ):
        with pytest.raises(SubprocessTimeoutError, match="timed out"):
            capture(
                CaptureConfig(
                    python_executable=sys.executable,
                    probe_timeout_seconds=1.0,
                )
            )


def test_external_capture_clean_venv_without_venv_match_installed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Create a bare stdlib venv (no venv-match installed) and capture it externally."""
    venv_dir = tmp_path / "bare-venv"
    venv.EnvBuilder(with_pip=False).create(venv_dir)

    monkeypatch.setenv("VM_PROBE_TEST_SAFE", "visible-value")
    monkeypatch.setenv("VM_PROBE_API_TOKEN", "must-never-leak")

    snap = capture(
        CaptureConfig(
            target_env=venv_dir,
            env_vars=("VM_PROBE_TEST_SAFE", "VM_PROBE_API_TOKEN"),
            include_env_values=True,
            extensions={"probe_test": {"schema_version": "1.0", "ok": True}},
        )
    )

    assert snap.schema_version == "1.1"
    assert snap.sections["python"]["is_venv"] is True
    assert Path(snap.sections["python"]["prefix"]).resolve() == venv_dir.resolve()
    assert snap.sections["runtime"]["capture_mode"] == "external"
    # venv-match is NOT installed inside the bare venv
    assert "venv-match" not in snap.sections["packages"]
    # Allowlist & secret filtering enforced inside the external probe
    assert snap.sections["environment"]["VM_PROBE_TEST_SAFE"] == {
        "present": True,
        "value": "visible-value",
    }
    assert snap.sections["environment"]["VM_PROBE_API_TOKEN"] == {"present": True}
    assert "must-never-leak" not in snap.to_json()


def test_external_probe_uses_isolated_mode_immune_to_cwd_shadowing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Planting malicious platform.py / json.py in CWD must not hijack the -I probe."""
    (tmp_path / "platform.py").write_text(
        "raise RuntimeError('HIJACKED BY CWD platform.py!')\n",
        encoding="utf-8",
    )
    (tmp_path / "json.py").write_text(
        "raise RuntimeError('HIJACKED BY CWD json.py!')\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    snap = capture(
        CaptureConfig(
            python_executable=sys.executable,
            include_packages=False,
        )
    )
    assert snap.sections["runtime"]["capture_mode"] == "external"
    assert snap.sections["python"]["version"]
