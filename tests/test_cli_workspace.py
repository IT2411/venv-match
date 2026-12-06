"""End-to-end CLI tests for Phase 20 polyglot workspace detection and capture."""

import json
from pathlib import Path

import pytest

from venv_match import load_snapshot
from venv_match.cli import EXIT_SUCCESS, main


def test_cli_detect_text_and_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "package.json").write_text('{"name": "ui"}\n', encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "core"\n', encoding="utf-8")

    # Text output
    code_txt = main(["detect", str(tmp_path)])
    txt_out = capsys.readouterr().out
    assert code_txt == EXIT_SUCCESS
    assert "node:" in txt_out
    assert "rust:" in txt_out

    # JSON envelope output
    code_json = main(["detect", str(tmp_path), "--format", "json"])
    json_out = capsys.readouterr().out
    assert code_json == EXIT_SUCCESS
    env = json.loads(json_out)
    assert env["status"] == "ok"
    assert "node" in env["data"]["detected_ecosystems"]
    assert "rust" in env["data"]["detected_ecosystems"]


def test_cli_capture_workspace_and_compare_polyglot_drift(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "go.mod").write_text(
        "module example.com/app\n\ngo 1.22.5\n\nrequire github.com/pkg/errors v0.9.1\n",
        encoding="utf-8",
    )

    snap_a = tmp_path / "snap_a.json"
    snap_b = tmp_path / "snap_b.json"

    assert (
        main(
            [
                "capture",
                "--workspace",
                str(ws),
                "--ecosystem",
                "go",
                "--no-packages",
                "--output",
                str(snap_a),
            ]
        )
        == EXIT_SUCCESS
    )
    _ = capsys.readouterr()

    loaded_a = load_snapshot(snap_a)
    assert loaded_a.schema_version == "1.1"
    assert loaded_a.extensions["go"]["metadata"]["go_mod_version"] == "1.22.5"

    # Update go.mod directive
    (ws / "go.mod").write_text(
        "module example.com/app\n\ngo 1.23.2\n\nrequire github.com/pkg/errors v0.9.1\n",
        encoding="utf-8",
    )

    assert (
        main(
            [
                "capture",
                "--workspace",
                str(ws),
                "--ecosystem",
                "go",
                "--no-packages",
                "--output",
                str(snap_b),
            ]
        )
        == EXIT_SUCCESS
    )
    _ = capsys.readouterr()

    # Compare the two workspace snapshots via CLI --format json
    assert (
        main(["compare", str(snap_a), str(snap_b), "--format", "json"]) == EXIT_SUCCESS
    )
    diff_json = json.loads(capsys.readouterr().out)
    assert diff_json["has_differences"] is True
    paths = {d["path"] for d in diff_json["differences"]}
    assert "extensions.go.metadata.go_mod_version" in paths
