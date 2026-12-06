# Changelog

All notable changes to this project will be documented in this file.

## [0.5.0] - 2026-04-06

### Added

- **Universal Polyglot Environment Provider Framework (Track 2):**
  - Added `EnvProvider` protocol, `ProviderDetection`, `ProviderSnapshot`, `ProviderRegistry`, `default_registry`, `detect_environments()`, and `capture_workspace()`.
  - Added 8 zero-dependency, read-only built-in ecosystem providers: `PythonVenvProvider` (`python_env`), `CondaProvider` (`conda`), `NodeProvider` (`node`), `RustProvider` (`rust`), `GoProvider` (`go`), `RubyProvider` (`ruby`), `JvmProvider` (`jvm`), and `ContainerAndNixProvider` (`container`).
  - Added `venv-match detect [PATH]` and `venv-match capture --workspace PATH` CLI commands producing unified, diffable Schema `1.1` snapshots across polyglot repositories.
  - Added `"workspace_providers"` capability to `CAPABILITIES`.

## [0.4.0] - 2026-04-06

### Added

- **Static Project Manifest Inspection & Diagnostics (`FR-03`, `venv-match[project]`):**
  - Added `inspect_project()` statically parsing `pyproject.toml` (PEP 621 & Poetry), `requirements.txt` (with strict root path-traversal protection and include-cycle detection), `setup.cfg`, and `setup.py` (AST-only, zero code execution).
  - Added `diagnose_project()` evaluating `requires-python` (`VM-PY-001`), PEP 508 environment markers, missing dependencies (`VM-DEP-001`), PEP 440 version conflicts (`VM-DEP-002`), and caller-supplied `external_constraints` (`VM-DEP-003`).
  - Added `venv-match diagnose` CLI command with `--env`, `--snapshot`, `--group`, `--constraint`, `--target-python`, `--target-platform`, and `--format text|json`.
  - Preserved strictly zero-dependency core (`pip install venv-match`) with actionable `MissingExtraError` guidance when `[project]` extra dependencies are absent.

## [0.3.0] - 2026-04-06

### Added

- **Python 3.13+ Support:** Lifted the `<3.13` upper cap (`requires-python = ">=3.10"`) and added optional `venv-match[project]` extra while keeping core `venv-match` zero-dependency.
- **External Environment Capture (`FR-01`):** `CaptureConfig(target_env=..., python_executable=...)` and `venv-match capture --target-env PATH` probe external virtual environments via an isolated (`python -I`) read-only stdlib probe without installing `venv-match` inside them.
- **Multi-Phase `InstallPlan` & Custom Index Routing (`FR-02`):** Added `InstallPhase`, `InstallPlan`, `install_packages()`, `load_install_plan()`, `create_venv(plan, ...)`, `venv-match create --plan`, and `venv-match install`, supporting custom HTTPS wheel indexes, phase locking (`lock_earlier_phases=True`), `pip`/`uv`/`auto` backends, strict URL/spec injection validation, and rollback cleanup on failure.
- **Schema `1.1` Namespaced Extensions (`FR-04`):** Added optional validated `extensions` namespace support, recursive extension diffing, `--ignore extensions.*` support, and recursive secret-key redaction.
- **Explicit Environment Validation (`FR-05`):** Added `validate_venv()` and `venv-match validate` checking interpreter boot/version, expected packages, `pip check` dependency consistency, and explicit isolated (`-I`) import smoke tests.
- **Capability Discovery & Typed Exceptions (`FR-06`):** Added `API_VERSION`, `CAPABILITIES`, `has_capability()`, `venv-match capabilities`, uniform JSON output envelopes, and structured `code`/`details` attributes across all `VenvMatchError` subclasses.

## [0.2.1] - 2026-04-06

### Changed

- Atomic file writes (`write_text_atomically`) with automatic parent directory creation for `Snapshot.save()` and `venv-match export --output`.
- Added 10 MiB snapshot input size guard (`MAX_SNAPSHOT_BYTES`) for safe untrusted file loading.
- Added strict validation for `--ignore` paths against known snapshot sections.
- Added subprocess timeouts and automatic partial-directory cleanup when `create_venv()` fails mid-installation.
- Deterministic sorting when resolving duplicate `.dist-info` distributions in `collect_packages_metadata()`.
- Expanded CI matrix to Linux, macOS, and Windows, and added automated `.github/workflows/release.yml` for GitHub Releases and PyPI Trusted Publishing.

## [0.2.0] - 2026-04-06

### Added

- `venv-match create` CLI command and `create_venv()` Python API to create a virtual environment and install pinned packages from a snapshot JSON file.
- `venv-match export` CLI command and `export_requirements()` Python API to export pinned `requirements.txt` specs from a snapshot.
- Strict package specifier validation to prevent `pip` option injection from untrusted snapshot files.

## [0.1.0] - 2026-04-06

### Added

- Structured environment snapshot collection, versioned (`1.0`) JSON schema, deterministic comparison engine, built-in diagnostic rules, privacy controls, and CLI (`capture`, `compare`, `inspect`).
