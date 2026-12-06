"""CLI parity and JSON envelope tests for Phase 16 (v0.3.0)."""

import json
import venv
from pathlib import Path

import pytest

from venv_match import InstallPhase, InstallPlan, load_snapshot
from venv_match.cli import (
    EXIT_DIFF_THRESHOLD_MET,
    EXIT_SUCCESS,
    EXIT_USAGE_ERROR,
    main,
)


def test_cli_capabilities_text_and_json(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["capabilities"]) == EXIT_SUCCESS
    text_out = capsys.readouterr().out
    assert "external_capture" in text_out

    assert main(["capabilities", "--format", "json"]) == EXIT_SUCCESS
    json_out = capsys.readouterr().out
    envelope = json.loads(json_out)
    assert envelope["schema_version"] == "1.0"
    assert envelope["tool"] == "venv-match"
    assert envelope["status"] == "ok"
    assert "external_capture" in envelope["data"]["capabilities"]
    assert "install_plans" in envelope["data"]["capabilities"]


def test_cli_capture_external_target_env(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    venv_dir = tmp_path / "ext-venv"
    venv.EnvBuilder(with_pip=False).create(venv_dir)
    out_file = tmp_path / "ext-snap.json"

    code = main(
        [
            "capture",
            "--target-env",
            str(venv_dir),
            "--output",
            str(out_file),
        ]
    )
    _ = capsys.readouterr()
    assert code == EXIT_SUCCESS
    snap = load_snapshot(out_file)
    assert snap.sections["runtime"]["capture_mode"] == "external"
    assert snap.sections["python"]["is_venv"] is True


def test_cli_create_and_install_with_plan_dry_run_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = InstallPlan(
        phases=(
            InstallPhase(
                name="custom-index",
                packages=("torch==2.6.0+rocm6.2",),
                index_url="https://download.pytorch.org/whl/rocm6.2",
            ),
            InstallPhase(name="app", packages=("requests==2.32.3",)),
        ),
        installer="pip",
    )
    plan_file = tmp_path / "install-plan.json"
    plan_file.write_text(json.dumps(plan.to_dict()), encoding="utf-8")

    # create --plan --dry-run --format json
    code_create = main(
        [
            "create",
            "--plan",
            str(plan_file),
            "--target",
            str(tmp_path / "planned-venv"),
            "--dry-run",
            "--format",
            "json",
        ]
    )
    out_create = capsys.readouterr().out
    assert code_create == EXIT_SUCCESS
    env_create = json.loads(out_create)
    assert env_create["status"] == "ok"
    assert env_create["data"]["dry_run"] is True
    assert len(env_create["data"]["phases"]) == 2

    # create without snapshot or --plan returns usage error 2
    assert main(["create"]) == EXIT_USAGE_ERROR
    _ = capsys.readouterr()

    # install --env <existing> --plan <plan> --dry-run --format json
    existing = tmp_path / "existing-venv"
    venv.EnvBuilder(with_pip=False).create(existing)
    code_inst = main(
        [
            "install",
            "--env",
            str(existing),
            "--plan",
            str(plan_file),
            "--dry-run",
            "--format",
            "json",
        ]
    )
    out_inst = capsys.readouterr().out
    assert code_inst == EXIT_SUCCESS
    env_inst = json.loads(out_inst)
    assert env_inst["data"]["dry_run"] is True


def test_cli_validate_passing_and_failing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    venv_dir = tmp_path / "val-venv"
    venv.EnvBuilder(with_pip=False).create(venv_dir)

    # Valid json import -> exit 0
    code_ok = main(
        [
            "validate",
            str(venv_dir),
            "--no-check-deps",
            "--verify-import",
            "json",
            "--format",
            "json",
        ]
    )
    out_ok = capsys.readouterr().out
    assert code_ok == EXIT_SUCCESS
    env_ok = json.loads(out_ok)
    assert env_ok["status"] == "ok"
    assert env_ok["data"]["is_valid"] is True

    # Nonexistent import -> exit 1
    code_fail = main(
        [
            "validate",
            str(venv_dir),
            "--no-check-deps",
            "--verify-import",
            "definitely_missing_mod_xyz",
            "--format",
            "json",
        ]
    )
    out_fail = capsys.readouterr().out
    assert code_fail == EXIT_DIFF_THRESHOLD_MET
    env_fail = json.loads(out_fail)
    assert env_fail["status"] == "failed"
    assert env_fail["data"]["is_valid"] is False
    assert len(env_fail["errors"]) == 1
