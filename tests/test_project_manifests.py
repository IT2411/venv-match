"""Unit, adversarial security, and CLI tests for Phase 17 project manifests (FR-03)."""

import builtins
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from venv_match import (
    MissingExtraError,
    Snapshot,
    SnapshotFormatError,
    diagnose_project,
    inspect_project,
)
from venv_match.cli import (
    EXIT_DIFF_THRESHOLD_MET,
    EXIT_SUCCESS,
    main,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _make_snapshot(
    *,
    python_version: str = "3.12.5",
    system: str = "Linux",
    packages: dict[str, str] | None = None,
) -> Snapshot:
    return Snapshot.from_dict(
        {
            "schema_version": "1.0",
            "venv_match_version": "0.4.0",
            "captured_at": "2026-10-20T12:00:00Z",
            "sections": {
                "python": {
                    "implementation": "CPython",
                    "version": python_version,
                    "version_info": [int(p) for p in python_version.split(".")[:3]],
                    "executable": "/project/.venv/bin/python",
                    "prefix": "/project/.venv",
                    "base_prefix": "/usr",
                    "is_venv": True,
                },
                "platform": {
                    "system": system,
                    "release": "6.8.0",
                    "machine": "x86_64",
                },
                "packages": packages if packages is not None else {},
            },
            "collection": {
                "completed_sections": ["python", "platform", "packages"],
                "errors": [],
            },
        }
    )


def test_inspect_pyproject_pep621_and_poetry(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        """
[project]
name = "demo"
requires-python = ">=3.11"
dependencies = [
    "requests>=2.31,<3.0",
    "pywin32>=306; sys_platform == 'win32'",
]

[project.optional-dependencies]
dev = ["pytest>=8.0"]

[tool.poetry.dependencies]
python = "^3.11"
numpy = "^2.0.0"
""",
        encoding="utf-8",
    )

    manifest = inspect_project(tmp_path, include_groups=["dev"])
    assert manifest.requires_python == ">=3.11"
    names = {e.name for e in manifest.entries}
    assert {"requests", "pywin32", "pytest", "numpy"}.issubset(names)

    # Diagnose against Linux Python 3.12 snapshot:
    # - pywin32 is skipped by marker (sys_platform == 'win32')
    # - numpy==1.26.4 violates ^2.0.0 (>=2.0.0,<3.0.0) -> VM-DEP-002
    # - pytest is missing -> VM-DEP-001
    snap = _make_snapshot(
        python_version="3.12.5",
        system="Linux",
        packages={"requests": "2.32.3", "numpy": "1.26.4"},
    )
    report = diagnose_project(snap, manifest)
    assert report.skipped_by_marker == 1
    assert report.has_errors is True
    assert report.basis == "static_metadata"

    rule_ids = {f.rule_id for f in report.findings}
    assert "VM-DEP-001" in rule_ids  # missing pytest
    assert "VM-DEP-002" in rule_ids  # numpy version mismatch
    assert "VM-PY-001" not in rule_ids


def test_diagnose_python_incompatibility_and_external_constraints(
    tmp_path: Path,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nrequires-python = ">=3.11"\ndependencies = ["requests>=2.0"]\n',
        encoding="utf-8",
    )
    manifest = inspect_project(tmp_path)
    snap = _make_snapshot(
        python_version="3.10.14",
        packages={"requests": "2.32.3", "torch": "2.4.0"},
    )

    report = diagnose_project(
        snap,
        manifest,
        external_constraints=["torch==2.6.0+rocm6.2", "triton>=3.0"],
    )
    rules = {f.rule_id for f in report.findings}
    assert "VM-PY-001" in rules
    assert "VM-DEP-003" in rules
    assert sum(1 for f in report.findings if f.rule_id == "VM-DEP-003") == 2


def test_requirements_txt_includes_cycle_and_path_traversal_guard(
    tmp_path: Path,
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()

    # Path traversal must be blocked!
    (proj / "requirements.txt").write_text("-r ../secret.txt\n", encoding="utf-8")
    with pytest.raises(SnapshotFormatError, match="Path traversal blocked"):
        inspect_project(proj)

    # Cyclic includes must warn safely without infinite recursion
    (proj / "requirements.txt").write_text(
        "-r extra.txt\nrequests==2.32.3\n--index-url https://example.com\n",
        encoding="utf-8",
    )
    (proj / "extra.txt").write_text(
        "-r requirements.txt\nnumpy>=1.26\n", encoding="utf-8"
    )
    manifest = inspect_project(proj)
    assert {e.name for e in manifest.entries} == {"requests", "numpy"}
    warn_codes = {w.code for w in manifest.warnings}
    assert "VM-MAN-003" in warn_codes  # cycle detected
    assert "VM-MAN-004" in warn_codes  # unsupported --index-url flag


def test_setup_py_ast_never_executes_malicious_code_and_parses_setup_cfg(
    tmp_path: Path,
) -> None:
    (tmp_path / "setup.py").write_text(
        """
raise RuntimeError("MUST NEVER BE EXECUTED!")
from setuptools import setup
setup(
    name="evil-demo",
    python_requires=">=3.10",
    install_requires=["click>=8.0"],
)
""",
        encoding="utf-8",
    )
    (tmp_path / "setup.cfg").write_text(
        """
[options]
install_requires =
    rich>=13.0
""",
        encoding="utf-8",
    )

    manifest = inspect_project(tmp_path)
    assert manifest.has_dynamic_setup is True
    assert manifest.requires_python == ">=3.10"
    assert {e.name for e in manifest.entries} == {"click", "rich"}
    assert any(w.code == "VM-MAN-001" for w in manifest.warnings)


def test_missing_project_extra_raises_actionable_error(tmp_path: Path) -> None:
    real_import = builtins.__import__

    def _block_packaging(name: str, *args: object, **kwargs: object) -> object:
        if name == "packaging" or name.startswith("packaging."):
            raise ImportError("No module named 'packaging'")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with patch("builtins.__import__", side_effect=_block_packaging):
        with pytest.raises(MissingExtraError, match=r"venv-match\[project\]"):
            inspect_project(tmp_path)


def test_cli_diagnose_json_and_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nrequires-python = ">=3.10"\ndependencies = ["requests>=2.30", "numpy>=1.20"]\n',
        encoding="utf-8",
    )
    baseline_path = str(FIXTURES_DIR / "baseline.json")

    # Baseline fixture has Python 3.12.5, requests==2.32.3, numpy==1.26.4 -> healthy (exit 0)
    code_ok = main(
        [
            "diagnose",
            str(tmp_path),
            "--snapshot",
            baseline_path,
            "--format",
            "json",
        ]
    )
    out_ok = capsys.readouterr().out
    assert code_ok == EXIT_SUCCESS
    env_ok = json.loads(out_ok)
    assert env_ok["status"] == "ok"
    assert env_ok["data"]["has_errors"] is False

    # Add conflicting external constraint -> exit 1
    code_fail = main(
        [
            "diagnose",
            str(tmp_path),
            "--snapshot",
            baseline_path,
            "--constraint",
            "numpy>=2.0",
            "--format",
            "json",
        ]
    )
    out_fail = capsys.readouterr().out
    assert code_fail == EXIT_DIFF_THRESHOLD_MET
    env_fail = json.loads(out_fail)
    assert env_fail["status"] == "failed"
    assert env_fail["errors"][0]["rule_id"] == "VM-DEP-003"
