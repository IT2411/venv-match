"""Unit and security tests for Phase 12 Schema 1.1 extensions and diffing."""

import copy
from pathlib import Path

import pytest

from venv_match import (
    CaptureConfig,
    InvalidIgnorePathError,
    Snapshot,
    SnapshotFormatError,
    capture,
    compare,
    load_snapshot,
)
from venv_match.reporting import (
    REDACTED_PLACEHOLDER,
    format_comparison_json,
    format_comparison_text,
    format_inspection_text,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_capture_with_extensions_emits_schema_1_1() -> None:
    snap = capture(
        CaptureConfig(
            include_packages=False,
            extensions={
                "gpu_bridge": {
                    "schema_version": "1.0",
                    "backend": "rocm",
                    "device_count": 2,
                }
            },
        )
    )
    assert snap.schema_version == "1.1"
    assert snap.extensions == {
        "gpu_bridge": {
            "backend": "rocm",
            "device_count": 2,
            "schema_version": "1.0",
        }
    }

    # Roundtrip JSON serialization preserves schema 1.1 & extensions
    reloaded = Snapshot.from_json(snap.to_json())
    assert reloaded.schema_version == "1.1"
    assert reloaded.extensions == snap.extensions


def test_schema_1_0_snapshot_has_empty_extensions() -> None:
    baseline = load_snapshot(FIXTURES_DIR / "baseline.json")
    assert baseline.schema_version == "1.0"
    assert baseline.extensions == {}


def test_extensions_rejected_on_schema_1_0() -> None:
    raw = load_snapshot(FIXTURES_DIR / "baseline.json").to_dict()
    raw["extensions"] = {"gpu_bridge": {"schema_version": "1.0"}}
    with pytest.raises(
        SnapshotFormatError, match="requires snapshot schema_version '1.1'"
    ):
        Snapshot.from_dict(raw)


@pytest.mark.parametrize(
    "bad_namespace",
    [
        "BadCamelCase",
        "1starts_with_digit",
        "has-hyphen",
        "a",
        "with space",
        "",
    ],
)
def test_invalid_extension_namespace_rejected(bad_namespace: str) -> None:
    raw = load_snapshot(FIXTURES_DIR / "baseline.json").to_dict()
    raw["schema_version"] = "1.1"
    raw["extensions"] = {bad_namespace: {"schema_version": "1.0"}}
    with pytest.raises(SnapshotFormatError, match="Invalid extension namespace"):
        Snapshot.from_dict(raw)


def test_extension_missing_schema_version_rejected() -> None:
    raw = load_snapshot(FIXTURES_DIR / "baseline.json").to_dict()
    raw["schema_version"] = "1.1"
    raw["extensions"] = {"gpu_bridge": {"backend": "cuda"}}
    with pytest.raises(
        SnapshotFormatError, match="missing required string field 'schema_version'"
    ):
        Snapshot.from_dict(raw)


def test_extension_nesting_depth_guard() -> None:
    nested: dict[str, object] = {"leaf": "ok"}
    for _ in range(20):
        nested = {"child": nested}
    raw = load_snapshot(FIXTURES_DIR / "baseline.json").to_dict()
    raw["schema_version"] = "1.1"
    raw["extensions"] = {"gpu_bridge": {"schema_version": "1.0", "deep": nested}}
    with pytest.raises(SnapshotFormatError, match="exceeds maximum nesting depth"):
        Snapshot.from_dict(raw)


def test_compare_diffs_extensions_and_respects_ignore_paths() -> None:
    base_dict = load_snapshot(FIXTURES_DIR / "baseline.json").to_dict()
    base_dict["schema_version"] = "1.1"
    base_dict["extensions"] = {
        "gpu_bridge": {
            "schema_version": "1.0",
            "backend": "cuda",
            "driver": {"version": "550.54", "vendor": "nvidia"},
        }
    }

    curr_dict = copy.deepcopy(base_dict)
    curr_dict["extensions"]["gpu_bridge"]["backend"] = "rocm"
    curr_dict["extensions"]["gpu_bridge"]["driver"]["version"] = "6.2.0"
    curr_dict["extensions"]["custom_tool"] = {"schema_version": "1.0", "enabled": True}

    snap_a = Snapshot.from_dict(base_dict)
    snap_b = Snapshot.from_dict(curr_dict)

    report = compare(snap_a, snap_b)
    by_path = {d.path: d for d in report.differences}

    assert by_path["extensions.gpu_bridge.backend"].change_type == "changed"
    assert by_path["extensions.gpu_bridge.backend"].baseline == "cuda"
    assert by_path["extensions.gpu_bridge.backend"].current == "rocm"
    assert "EXTENSION_CHANGED" in by_path["extensions.gpu_bridge.backend"].rule_ids

    assert by_path["extensions.gpu_bridge.driver.version"].change_type == "changed"
    assert by_path["extensions.custom_tool"].change_type == "added"

    # Ignoring extensions.gpu_bridge skips all nested fields under gpu_bridge
    ignored_report = compare(
        snap_a,
        snap_b,
        ignore_paths=["extensions.gpu_bridge"],
    )
    remaining_paths = {d.path for d in ignored_report.differences}
    assert remaining_paths == {"extensions.custom_tool"}

    # Ignoring all extensions yields zero diffs
    no_ext_report = compare(snap_a, snap_b, ignore_paths=["extensions"])
    assert not no_ext_report.has_differences

    # Invalid extension ignore path raises InvalidIgnorePathError
    with pytest.raises(InvalidIgnorePathError, match="Invalid extension ignore path"):
        compare(snap_a, snap_b, ignore_paths=["extensions.BadNamespace.field"])


def test_extension_secret_keys_redacted_across_all_reports() -> None:
    secret_a = "ghp_secret_old_111"
    secret_b = "ghp_secret_new_222"

    base_dict = load_snapshot(FIXTURES_DIR / "baseline.json").to_dict()
    base_dict["schema_version"] = "1.1"
    base_dict["extensions"] = {
        "my_tool": {
            "schema_version": "1.0",
            "api_token": secret_a,
            "nested": {"db_password": secret_a},
        }
    }
    curr_dict = copy.deepcopy(base_dict)
    curr_dict["extensions"]["my_tool"]["api_token"] = secret_b
    curr_dict["extensions"]["my_tool"]["nested"]["db_password"] = secret_b

    snap_a = Snapshot.from_dict(base_dict)
    snap_b = Snapshot.from_dict(curr_dict)
    report = compare(snap_a, snap_b)

    text_report = format_comparison_text(report)
    json_report = format_comparison_json(report)
    inspect_report = format_inspection_text(snap_b)

    for output in (text_report, json_report, inspect_report):
        assert secret_a not in output
        assert secret_b not in output
        assert REDACTED_PLACEHOLDER in output
