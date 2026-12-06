"""Unit and integration tests for Phase 19 built-in polyglot environment providers."""

import json
from pathlib import Path

from venv_match import (
    CaptureConfig,
    capture_workspace,
    compare,
    default_registry,
    detect_environments,
)


def test_default_registry_contains_all_eight_ecosystems() -> None:
    assert default_registry.list_ecosystems() == (
        "conda",
        "container",
        "go",
        "jvm",
        "node",
        "python_env",
        "ruby",
        "rust",
    )


def test_polyglot_workspace_detects_captures_and_diffs_all_ecosystems(
    tmp_path: Path,
) -> None:
    # 1. Conda metadata
    conda_meta = tmp_path / ".conda" / "conda-meta"
    conda_meta.mkdir(parents=True)
    (conda_meta / "openssl-3.3.1-h1234.json").write_text(
        json.dumps({"name": "openssl", "version": "3.3.1", "build": "h1234"}),
        encoding="utf-8",
    )

    # 2. Node.js node_modules (including scoped package) & .nvmrc
    (tmp_path / "package.json").write_text('{"name": "web-app"}\n', encoding="utf-8")
    (tmp_path / ".nvmrc").write_text("20.17.0\n", encoding="utf-8")
    nm_react = tmp_path / "node_modules" / "react"
    nm_react.mkdir(parents=True)
    (nm_react / "package.json").write_text(
        '{"name": "react", "version": "18.3.1"}\n', encoding="utf-8"
    )
    nm_scoped = tmp_path / "node_modules" / "@types" / "node"
    nm_scoped.mkdir(parents=True)
    (nm_scoped / "package.json").write_text(
        '{"name": "@types/node", "version": "20.14.0"}\n', encoding="utf-8"
    )

    # 3. Rust Cargo.toml & Cargo.lock
    (tmp_path / "Cargo.toml").write_text(
        '[package]\nname = "native"\n', encoding="utf-8"
    )
    (tmp_path / "Cargo.lock").write_text(
        '[[package]]\nname = "serde"\nversion = "1.0.210"\n\n'
        '[[package]]\nname = "tokio"\nversion = "1.40.0"\n',
        encoding="utf-8",
    )

    # 4. Go go.mod
    (tmp_path / "go.mod").write_text(
        "module example.com/svc\n\ngo 1.23.1\n\nrequire (\n"
        "\tgithub.com/gin-gonic/gin v1.10.0\n)\n",
        encoding="utf-8",
    )

    # 5. Ruby Gemfile.lock & .ruby-version
    (tmp_path / ".ruby-version").write_text("3.3.5\n", encoding="utf-8")
    (tmp_path / "Gemfile.lock").write_text(
        "GEM\n  specs:\n    rails (7.2.1)\n    rack (3.1.7)\n\nPLATFORMS\n  ruby\n",
        encoding="utf-8",
    )

    # 6. JVM pom.xml & .sdkmanrc
    (tmp_path / "pom.xml").write_text("<project/>\n", encoding="utf-8")
    (tmp_path / ".sdkmanrc").write_text("java=21.0.4-tem\n", encoding="utf-8")

    # 7. Container Dockerfile, Devcontainer, and Nix flake.lock
    (tmp_path / "Dockerfile").write_text(
        "FROM python:3.12-slim AS builder\nRUN echo hi\n", encoding="utf-8"
    )
    (tmp_path / ".devcontainer").mkdir()
    (tmp_path / ".devcontainer" / "devcontainer.json").write_text(
        '{"image": "mcr.microsoft.com/devcontainers/base:ubuntu"}\n',
        encoding="utf-8",
    )
    (tmp_path / "flake.lock").write_text(
        json.dumps(
            {
                "nodes": {
                    "root": {"inputs": {"nixpkgs": "nixpkgs"}},
                    "nixpkgs": {"locked": {"rev": "abc123def456"}},
                }
            }
        ),
        encoding="utf-8",
    )

    detections = detect_environments(tmp_path)
    detected_slugs = {d.ecosystem for d in detections if d.detected}
    assert {
        "conda",
        "container",
        "go",
        "jvm",
        "node",
        "ruby",
        "rust",
    }.issubset(detected_slugs)

    snap_before = capture_workspace(
        tmp_path,
        capture_config=CaptureConfig(include_packages=False),
    )
    assert snap_before.schema_version == "1.1"
    assert snap_before.extensions["conda"]["packages"]["openssl"] == "3.3.1=h1234"
    assert snap_before.extensions["node"]["packages"]["react"] == "18.3.1"
    assert snap_before.extensions["node"]["packages"]["@types/node"] == "20.14.0"
    assert snap_before.extensions["rust"]["packages"]["serde"] == "1.0.210"
    assert (
        snap_before.extensions["go"]["packages"]["github.com/gin-gonic/gin"]
        == "v1.10.0"
    )
    assert snap_before.extensions["ruby"]["packages"]["rails"] == "7.2.1"
    assert snap_before.extensions["jvm"]["packages"]["java"] == "21.0.4-tem"
    assert (
        snap_before.extensions["container"]["packages"]["nix:nixpkgs"] == "abc123def456"
    )
    assert (
        snap_before.extensions["container"]["packages"]["dockerfile:stage-0"]
        == "python:3.12-slim"
    )

    # Simulate drift in Node (react upgraded) and Rust (tokio upgraded)
    (nm_react / "package.json").write_text(
        '{"name": "react", "version": "19.0.0"}\n', encoding="utf-8"
    )
    (tmp_path / "Cargo.lock").write_text(
        '[[package]]\nname = "serde"\nversion = "1.0.210"\n\n'
        '[[package]]\nname = "tokio"\nversion = "1.41.0"\n',
        encoding="utf-8",
    )

    snap_after = capture_workspace(
        tmp_path,
        capture_config=CaptureConfig(include_packages=False),
    )
    report = compare(snap_before, snap_after)
    by_path = {d.path: d for d in report.differences}

    assert by_path["extensions.node.packages.react"].baseline == "18.3.1"
    assert by_path["extensions.node.packages.react"].current == "19.0.0"
    assert by_path["extensions.rust.packages.tokio"].baseline == "1.40.0"
    assert by_path["extensions.rust.packages.tokio"].current == "1.41.0"
