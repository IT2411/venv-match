"""Unit, security, and multi-phase execution tests for Phase 14 InstallPlan (FR-02)."""

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from venv_match import (
    DependencyInstallError,
    InstallPhase,
    InstallPlan,
    InvalidIndexUrlError,
    InvalidPackageSpecError,
    RuntimeNotFoundError,
    VenvActionResult,
    create_venv,
    install_packages,
    load_install_plan,
)
from venv_match.install_plan import validate_index_url, validate_package_spec
from venv_match.recreate import _resolve_venv_python_path


@pytest.mark.parametrize(
    "valid_spec",
    [
        "requests",
        "numpy==2.1.1",
        "torch==2.6.0+rocm6.2",
        "torchvision==0.21.0+cu124",
        "pydantic[email,timezone]>=2.0,<3.0",
        "scipy!=1.12.0,>=1.10.0",
    ],
)
def test_validate_package_spec_accepts_valid_pep440_and_local_versions(
    valid_spec: str,
) -> None:
    assert validate_package_spec(valid_spec) == valid_spec


@pytest.mark.parametrize(
    "bad_spec",
    [
        "--extra-index-url=https://evil.example",
        "-e .",
        "requests; rm -rf /",
        "requests\n--index-url https://evil.example",
        "pkg @ https://example.com/pkg.whl",
        "",
        "   ",
    ],
)
def test_validate_package_spec_rejects_injection_and_direct_urls_by_default(
    bad_spec: str,
) -> None:
    with pytest.raises(InvalidPackageSpecError):
        validate_package_spec(bad_spec)


def test_validate_package_spec_allows_direct_url_when_opted_in() -> None:
    spec = "my-pkg @ https://wheels.example.com/my_pkg-1.0.0-py3-none-any.whl"
    assert validate_package_spec(spec, allow_direct_urls=True) == spec


def test_validate_index_url_policy() -> None:
    assert (
        validate_index_url("https://download.pytorch.org/whl/rocm6.2")
        == "https://download.pytorch.org/whl/rocm6.2"
    )

    # Embedded credentials always rejected
    with pytest.raises(InvalidIndexUrlError, match="embedded credentials"):
        validate_index_url("https://user:pass@wheels.example.com/simple")

    # Leading flag rejected
    with pytest.raises(InvalidIndexUrlError, match="Unsafe index URL"):
        validate_index_url("--trusted-host=evil.example")

    # http:// and file:// rejected by default
    with pytest.raises(InvalidIndexUrlError, match="Insecure index URL"):
        validate_index_url("http://127.0.0.1:8080/simple")
    with pytest.raises(InvalidIndexUrlError, match="Insecure index URL"):
        validate_index_url("file:///tmp/wheelhouse")

    # Permitted when allow_insecure_index=True
    assert (
        validate_index_url("http://127.0.0.1:8080/simple", allow_insecure_index=True)
        == "http://127.0.0.1:8080/simple"
    )
    assert (
        validate_index_url("file:///tmp/wheelhouse", allow_insecure_index=True)
        == "file:///tmp/wheelhouse"
    )


def test_load_install_plan_roundtrip(tmp_path: Path) -> None:
    plan = InstallPlan(
        phases=(
            InstallPhase(
                name="gpu-core",
                packages=("torch==2.6.0+rocm6.2",),
                index_url="https://download.pytorch.org/whl/rocm6.2",
            ),
            InstallPhase(
                name="app-deps",
                packages=("numpy>=1.26,<3.0", "requests==2.32.3"),
            ),
        ),
        installer="pip",
        lock_earlier_phases=True,
    )
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan.to_dict()), encoding="utf-8")

    loaded = load_install_plan(plan_file)
    assert loaded.to_dict() == plan.to_dict()


def test_create_venv_with_plan_dry_run_and_installer_backends(tmp_path: Path) -> None:
    plan = InstallPlan(
        phases=(
            InstallPhase(
                name="phase-1",
                packages=("torch==2.6.0+rocm6.2",),
                index_url="https://download.pytorch.org/whl/rocm6.2",
            ),
            InstallPhase(
                name="phase-2",
                packages=("requests==2.32.3",),
                constraints=("urllib3<3.0",),
            ),
        ),
        installer="pip",
    )
    target = tmp_path / "dry-venv"
    res = create_venv(plan, target, dry_run=True)

    assert isinstance(res, VenvActionResult)
    assert res.dry_run is True
    assert res.installer_used == "pip"
    assert not target.exists()
    assert len(res.phases) == 2
    assert "--index-url" in res.phases[0].command
    assert "https://download.pytorch.org/whl/rocm6.2" in res.phases[0].command
    assert "--constraint" in res.phases[1].command

    # uv backend raises RuntimeNotFoundError if uv is missing
    uv_plan = InstallPlan(
        phases=(InstallPhase(name="p1", packages=("requests",)),),
        installer="uv",
    )
    with patch("venv_match.install_plan.shutil.which", return_value=None):
        with pytest.raises(RuntimeNotFoundError, match="'uv' was not found"):
            create_venv(uv_plan, target, dry_run=True)

    # auto backend falls back cleanly to pip when uv is absent
    auto_plan = InstallPlan(
        phases=(InstallPhase(name="p1", packages=("requests",)),),
        installer="auto",
    )
    with patch("venv_match.install_plan.shutil.which", return_value=None):
        auto_res = create_venv(auto_plan, target, dry_run=True)
        assert auto_res.installer_used == "pip"


def test_multi_phase_locking_passes_phase1_pin_as_constraint_to_phase2(
    tmp_path: Path,
) -> None:
    target = tmp_path / "locked-venv"
    plan = InstallPlan(
        phases=(
            InstallPhase(
                name="custom-index",
                packages=("torch==2.6.0+rocm6.2",),
                index_url="https://download.pytorch.org/whl/rocm6.2",
            ),
            InstallPhase(
                name="pypi-deps",
                packages=("accelerate>=1.0",),
            ),
        ),
        lock_earlier_phases=True,
    )

    captured_constraints: list[str] = []

    def _fake_run(
        cmd: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        if len(cmd) >= 3 and cmd[1:3] == ["-m", "venv"]:
            venv_py = _resolve_venv_python_path(target)
            venv_py.parent.mkdir(parents=True, exist_ok=True)
            venv_py.write_text("", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "--constraint" in cmd:
            c_idx = cmd.index("--constraint")
            c_file = Path(cmd[c_idx + 1])
            captured_constraints.append(c_file.read_text(encoding="utf-8"))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with (
        patch("venv_match.recreate.subprocess.run", side_effect=_fake_run),
        patch("venv_match.install_plan.subprocess.run", side_effect=_fake_run),
        patch(
            "venv_match.install_plan._capture_installed_packages_map",
            return_value={"torch": "2.6.0+rocm6.2", "pip": "24.0"},
        ),
    ):
        res = create_venv(plan, target)

    assert not res.dry_run
    assert len(res.phases) == 2
    assert res.phases[1].applied_constraints == ("torch==2.6.0+rocm6.2",)
    assert captured_constraints == ["torch==2.6.0+rocm6.2\n"]


def test_create_venv_plan_cleans_up_target_on_phase_failure(tmp_path: Path) -> None:
    target = tmp_path / "failing-venv"
    plan = InstallPlan(
        phases=(
            InstallPhase(name="phase-1", packages=("requests==2.32.3",)),
            InstallPhase(name="phase-2", packages=("nonexistent-pkg==9.9.9",)),
        ),
        lock_earlier_phases=False,
    )

    install_calls = 0

    def _fake_run(
        cmd: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        nonlocal install_calls
        if len(cmd) >= 3 and cmd[1:3] == ["-m", "venv"]:
            venv_py = _resolve_venv_python_path(target)
            venv_py.parent.mkdir(parents=True, exist_ok=True)
            venv_py.write_text("", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        install_calls += 1
        if install_calls == 2:
            raise subprocess.CalledProcessError(
                1, cmd, output="", stderr="ERROR: No matching distribution found"
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with patch("subprocess.run", side_effect=_fake_run):
        with pytest.raises(DependencyInstallError) as exc_info:
            create_venv(plan, target)

    assert exc_info.value.details["failed_phase"] == "phase-2"
    assert exc_info.value.details["completed_phases"] == ["phase-1"]
    # Partial venv directory must be cleaned up automatically
    assert not target.exists()


def test_install_packages_into_existing_venv_reports_phase_failure(
    tmp_path: Path,
) -> None:
    existing_venv = tmp_path / "existing-venv"
    venv_py = _resolve_venv_python_path(existing_venv)
    venv_py.parent.mkdir(parents=True, exist_ok=True)
    venv_py.write_text("", encoding="utf-8")
    venv_py.chmod(0o755)

    plan = InstallPlan(
        phases=(InstallPhase(name="extras", packages=("rich==13.9.0",)),),
        lock_earlier_phases=False,
    )

    with patch(
        "venv_match.install_plan.subprocess.run",
        side_effect=subprocess.CalledProcessError(
            1, ["pip"], output="", stderr="network error"
        ),
    ):
        with pytest.raises(DependencyInstallError) as exc_info:
            install_packages(existing_venv, plan)

    assert exc_info.value.details["failed_phase"] == "extras"
    # Existing venv is NOT deleted on install_packages failure
    assert existing_venv.exists()
