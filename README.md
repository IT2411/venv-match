# Venv Match

**Capture any environment. Compare it with another. Diagnose, validate, and recreate with confidence.**

Venv Match (`venv-match`) is a typed, security-hardened, zero-dependency core environment intelligence, comparison, diagnostics, and recreation library & CLI—built first-class for Python virtual environments and extensible across polyglot workspaces (**Conda/Mamba, Node.js, Rust, Go, Ruby, JVM, Nix, and Containers**).

## Key Features

- **Zero-Dependency Core + Optional `[project]` Extra:** `pip install venv-match` uses only the Python standard library (`>=3.10`). Add `pip install "venv-match[project]"` for static PEP 440/508 project manifest diagnostics.
- **In-Process & External Python Capture (`FR-01`):** Snapshot the current interpreter or probe any external `.venv` via isolated `python -I` without installing `venv-match` inside it.
- **Deterministic Comparison & Schema `1.1` Extensions (`FR-04`):** Detect `added`, `removed`, `changed`, and `unknown` drift across core sections and namespaced tool extensions (`extensions.<namespace>.*`).
- **Multi-Phase `InstallPlan` & Custom Wheel Index Routing (`FR-02`):** Create or update virtual environments using ordered phases, custom HTTPS wheel indexes, phase locking (`lock_earlier_phases=True`), `pip`/`uv`/`auto` backends, strict argument/URL validation, and rollback cleanup.
- **Static Project Diagnostics (`FR-03`, `[project]` extra):** Statically parse `pyproject.toml` (PEP 621 & Poetry), `requirements.txt` (path-traversal & cycle safe), `setup.cfg`, and `setup.py` (AST-only, zero execution) against a snapshot and optional `external_constraints`.
- **Explicit Environment Validation (`FR-05`):** Verify interpreter boot, expected package versions, `pip check` consistency, and isolated (`-I`) import smoke checks.
- **Universal Polyglot Workspace Providers (`v0.5.0`):** Detect, capture, and diff **Python, Conda/Mamba, Node.js, Rust, Go, Ruby, JVM, and Nix/Docker/Devcontainer** environments in a single unified Schema `1.1` snapshot.
- **Privacy & Security by Default:** Allowlist-only environment variable capture, recursive secret-key redaction (`TOKEN`, `SECRET`, `PASSWORD`, `API_KEY`, etc.), 10 MiB untrusted snapshot size guard, and atomic file writes.

## Installation

~~~~bash
# Zero-dependency core (Python 3.10+)
pip install venv-match

# With static project manifest diagnostics (packaging + tomli on Python 3.10)
pip install "venv-match[project]"
~~~~

## Quickstart (CLI)

~~~~bash
# Capture current or external Python virtual environment
venv-match capture --output baseline.json --env TZ --env LANG
venv-match capture --target-env ./.venv --output ext-snap.json

# Detect & capture a polyglot workspace (Python, Node, Rust, Go, Conda, Docker, etc.)
venv-match detect .
venv-match capture --workspace . --output workspace.json

# Inspect and compare snapshots (text or JSON)
venv-match inspect baseline.json
venv-match compare baseline.json current.json --min-severity medium

# Export requirements or recreate a virtual environment (from snapshot or multi-phase plan)
venv-match export baseline.json --output requirements.txt
venv-match create baseline.json --target .venv-recreated --dry-run
venv-match create --plan install-plan.json --target .venv --dry-run
venv-match install --env ./.venv --plan install-plan.json --dry-run

# Validate an environment & diagnose project manifests
venv-match validate ./.venv --check-deps --verify-import json --format json
venv-match diagnose . --env ./.venv --format json
venv-match capabilities --format json
~~~~

## Quickstart (Python API)

~~~~python
from venv_match import (
    CaptureConfig,
    InstallPhase,
    InstallPlan,
    capture,
    capture_workspace,
    compare,
    create_venv,
    detect_environments,
    validate_venv,
)

# External read-only capture (no venv-match needed in target .venv)
snap = capture(CaptureConfig(target_env="./.venv"))

# Polyglot workspace detection and capture
envs = detect_environments(".")
ws_snap = capture_workspace(".")

# Multi-phase InstallPlan with custom wheel index & phase locking
plan = InstallPlan(
    phases=(
        InstallPhase(
            name="custom-wheels",
            packages=("torch==2.6.0+rocm6.2",),
            index_url="https://download.pytorch.org/whl/rocm6.2",
        ),
        InstallPhase(name="app-deps", packages=("numpy>=1.26,<3.0",)),
    ),
    installer="auto",
    lock_earlier_phases=True,
)
preview = create_venv(plan, ".venv-new", dry_run=True)

# Explicit health & import validation
health = validate_venv("./.venv", verify_imports=("json",))
~~~~

## Exit Codes

| Exit Code | Meaning |
|---|---|
| `0` | Success (no threshold-exceeding diffs, diagnostic errors, or validation failures). |
| `1` | Differences met threshold (`compare`), or diagnostic/validation failure (`diagnose`, `validate`). |
| `2` | Invalid CLI arguments, invalid `--ignore` path, invalid URL/config, or missing `[project]` extra. |
| `3` | Snapshot, manifest, or plan load/parse/size-limit error. |
| `4` | Collection, probe/subprocess timeout, venv creation, or package installation error. |
| `5` | Unsupported snapshot schema version. |

## License

MIT
