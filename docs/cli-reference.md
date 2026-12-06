# CLI Reference (`venv-match`)

## Synopsis

~~~~bash
venv-match [--version] [--help] <command> [options]
~~~~

## Commands

### `venv-match capture`

Captures the current interpreter, an external virtual environment, or an entire polyglot workspace into a validated JSON snapshot.

~~~~bash
venv-match capture --output baseline.json [options]
~~~~

**Options:**
- `--output PATH`, `-o PATH` (required): Output snapshot JSON file path.
- `--target-env PATH`: Probe an external virtual environment via isolated `python -I`.
- `--python PATH`: Probe an explicit external Python interpreter executable.
- `--probe-timeout SECONDS`: External probe timeout (default: `30.0`).
- `--workspace PATH`: Capture all detected polyglot environments in `PATH` into Schema `1.1` `extensions`.
- `--ecosystem SLUG`: Limit `--workspace` capture to specific provider(s) (repeatable).
- `--include-packages` / `--no-packages`: Enable or disable Python package collection.
- `--env NAME`: Allowlist an environment variable name (repeatable).
- `--env-values`: Opt in to recording values for allowlisted non-secret env vars.
- `--overwrite`: Permit overwriting an existing output file.

### `venv-match detect`

Scans a workspace directory for supported virtual/runtime environments (`python_env`, `conda`, `node`, `rust`, `go`, `ruby`, `jvm`, `container`).

~~~~bash
venv-match detect [PATH] [--ecosystem SLUG ...] [--format text|json]
~~~~

### `venv-match compare`

Compares two snapshots (Schema `1.0` or `1.1`) across core sections and `extensions`.

~~~~bash
venv-match compare baseline.json current.json [--format text|json] [--fail-on-diff] [--min-severity low|medium|high|critical] [--ignore PATH ...]
~~~~

### `venv-match inspect`

Displays snapshot metadata, completed sections, packages, and redacted extensions.

~~~~bash
venv-match inspect baseline.json
~~~~

### `venv-match export`

Exports pinned `package==version` requirements from a snapshot.

~~~~bash
venv-match export baseline.json [--output requirements.txt] [--include-build-tools] [--overwrite]
~~~~

### `venv-match create`

Creates a virtual environment from either a snapshot or a multi-phase `InstallPlan` JSON file.

~~~~bash
venv-match create baseline.json --target .venv [--python PATH] [--include-build-tools] [--overwrite] [--dry-run] [--format text|json]
venv-match create --plan install-plan.json --target .venv [--python PATH] [--overwrite] [--dry-run] [--format text|json]
~~~~

### `venv-match install`

Executes a multi-phase `InstallPlan` against an existing virtual environment.

~~~~bash
venv-match install --env ./.venv --plan install-plan.json [--dry-run] [--format text|json]
~~~~

### `venv-match validate`

Validates an existing virtual environment's interpreter, `pip check` consistency, and explicit isolated imports.

~~~~bash
venv-match validate ./.venv [--expected-python PREFIX] [--check-deps|--no-check-deps] [--verify-import MODULE ...] [--timeout SECONDS] [--format text|json]
~~~~

### `venv-match diagnose`

Statically diagnoses project manifests (`pyproject.toml`, `requirements.txt`, `setup.cfg`, `setup.py`) against a snapshot or environment (requires `venv-match[project]`).

~~~~bash
venv-match diagnose PROJECT_PATH [--env PATH | --snapshot FILE] [--group NAME ...] [--constraint SPEC ...] [--target-python VER] [--target-platform OS] [--format text|json]
~~~~

### `venv-match capabilities`

Prints machine-readable API version and supported capabilities.

~~~~bash
venv-match capabilities [--format text|json]
~~~~
