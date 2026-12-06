"""Isolated read-only external environment probe (FR-01)."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from venv_match.collectors.environment import SECRET_KEYWORDS
from venv_match.config import CaptureConfig
from venv_match.exceptions import (
    CollectionError,
    EnvironmentNotFoundError,
    SnapshotFormatError,
    SnapshotSizeLimitError,
    SubprocessTimeoutError,
)
from venv_match.schema import MAX_SNAPSHOT_BYTES

_EXTERNAL_PROBE_SCRIPT = r"""
import datetime
import importlib.metadata
import json
import locale
import os
import platform
import re
import sys
import time

cfg = json.loads(sys.argv[1])
secret_keywords = tuple(cfg["secret_keywords"])
pkg_norm_re = re.compile(r"[-_.]+")

sections = {}
completed = []
errors = []

base_prefix = getattr(sys, "base_prefix", sys.prefix) or sys.prefix
real_prefix = getattr(sys, "real_prefix", None)
is_venv = (real_prefix is not None) or (sys.prefix != base_prefix)

sections["python"] = {
    "implementation": platform.python_implementation() or sys.implementation.name,
    "version": platform.python_version(),
    "version_info": [int(sys.version_info[0]), int(sys.version_info[1]), int(sys.version_info[2])],
    "executable": sys.executable or "unknown",
    "prefix": sys.prefix or "unknown",
    "base_prefix": base_prefix,
    "is_venv": bool(is_venv),
}
completed.append("python")

if cfg["include_platform"]:
    try:
        def _clean(val):
            s = val.strip() if isinstance(val, str) else ""
            return s if s else None
        sections["platform"] = {
            "system": _clean(platform.system()),
            "release": _clean(platform.release()),
            "machine": _clean(platform.machine()),
        }
        completed.append("platform")
    except Exception as exc:
        errors.append({"section": "platform", "message": str(exc), "error_type": type(exc).__name__})

if cfg["include_packages"]:
    try:
        pairs = []
        for dist in importlib.metadata.distributions():
            try:
                meta = dist.metadata
                raw_name = meta["Name"] if meta is not None else None
                raw_ver = getattr(dist, "version", None)
                if not raw_name and meta is not None:
                    raw_name = meta.get("Name")
                if not raw_ver and meta is not None:
                    raw_ver = meta.get("Version")
                if not isinstance(raw_name, str) or not raw_name.strip():
                    continue
                if not isinstance(raw_ver, str) or not raw_ver.strip():
                    continue
                norm_name = pkg_norm_re.sub("-", raw_name.strip()).lower()
                pairs.append((norm_name, raw_ver.strip()))
            except Exception:
                continue
        pairs.sort()
        sections["packages"] = dict(pairs)
        completed.append("packages")
    except Exception as exc:
        errors.append({"section": "packages", "message": str(exc), "error_type": type(exc).__name__})

if cfg["include_runtime"]:
    try:
        try:
            cwd = os.getcwd() or None
        except Exception:
            cwd = None
        tz = os.environ.get("TZ", "").strip() or None
        if not tz:
            try:
                now_tz = datetime.datetime.now().astimezone().tzname()
                tz = now_tz.strip() if now_tz and now_tz.strip() else None
            except Exception:
                tz = None
        if not tz and time.tzname and time.tzname[0]:
            tz = time.tzname[0].strip() or None
        loc = None
        try:
            lang_code, encoding = locale.getlocale()
            if lang_code and encoding:
                loc = f"{lang_code}.{encoding}"
            elif lang_code:
                loc = str(lang_code)
        except Exception:
            pass
        if not loc:
            for k in ("LC_ALL", "LC_CTYPE", "LANG"):
                v = os.environ.get(k, "").strip()
                if v:
                    loc = v
                    break
        sections["runtime"] = {
            "working_directory": cwd,
            "timezone": tz,
            "locale": loc,
            "capture_mode": "external",
        }
        completed.append("runtime")
    except Exception as exc:
        errors.append({"section": "runtime", "message": str(exc), "error_type": type(exc).__name__})

env_out = {}
include_vals = bool(cfg["include_env_values"])
for var_name in cfg["env_vars"]:
    present = var_name in os.environ
    entry = {"present": present}
    upper_name = var_name.upper()
    is_secret = any(kw in upper_name for kw in secret_keywords)
    if include_vals and not is_secret:
        entry["value"] = os.environ[var_name] if present else None
    env_out[var_name] = entry
sections["environment"] = env_out
completed.append("environment")

sys.stdout.write(json.dumps({"sections": sections, "completed_sections": completed, "errors": errors}))
"""


def resolve_environment_python(target_env: Path | str) -> Path:
    """Resolve and validate the Python executable inside a virtual environment directory."""
    env_path = Path(target_env)
    if not env_path.exists() or not env_path.is_dir():
        raise EnvironmentNotFoundError(
            f"Target virtual environment directory not found: '{env_path}'.",
            details={"target_env": str(env_path)},
        )

    candidates: list[Path]
    if os.name == "nt":
        candidates = [
            env_path / "Scripts" / "python.exe",
            env_path / "python.exe",
        ]
    else:
        candidates = [
            env_path / "bin" / "python",
            env_path / "bin" / "python3",
        ]

    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate

    raise EnvironmentNotFoundError(
        f"No executable Python interpreter found inside virtual environment '{env_path}'.",
        details={
            "target_env": str(env_path),
            "checked_paths": [str(c) for c in candidates],
        },
    )


def resolve_python_executable(python_executable: Path | str) -> Path:
    """Validate an explicit Python interpreter path."""
    exe_path = Path(python_executable)
    if not exe_path.is_file() or not os.access(exe_path, os.X_OK):
        raise EnvironmentNotFoundError(
            f"Python executable not found or not executable: '{exe_path}'.",
            details={"python_executable": str(exe_path)},
        )
    return exe_path


def run_external_probe(
    config: CaptureConfig,
) -> tuple[dict[str, Any], list[str], list[dict[str, str]]]:
    """Execute the isolated stdlib JSON probe against an external Python interpreter."""
    if config.target_env is not None:
        resolved_python = resolve_environment_python(config.target_env)
    elif config.python_executable is not None:
        resolved_python = resolve_python_executable(config.python_executable)
    else:
        raise ValueError(
            "External probe requires either 'target_env' or 'python_executable'."
        )

    probe_cfg = {
        "include_platform": config.include_platform,
        "include_packages": config.include_packages,
        "include_runtime": config.include_runtime,
        "env_vars": list(config.env_vars),
        "include_env_values": config.include_env_values,
        "secret_keywords": list(SECRET_KEYWORDS),
    }

    cmd = [
        str(resolved_python),
        "-I",
        "-c",
        _EXTERNAL_PROBE_SCRIPT,
        json.dumps(probe_cfg),
    ]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            timeout=config.probe_timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise SubprocessTimeoutError(
            f"External environment probe timed out after {config.probe_timeout_seconds}s "
            f"for '{resolved_python}'.",
            details={
                "python_executable": str(resolved_python),
                "timeout_seconds": config.probe_timeout_seconds,
            },
        ) from exc
    except subprocess.CalledProcessError as exc:
        stderr_excerpt = (exc.stderr or "").strip()[:500]
        raise CollectionError(
            f"External environment probe failed for '{resolved_python}' "
            f"(exit code {exc.returncode}): {stderr_excerpt or 'no stderr output'}",
            details={
                "python_executable": str(resolved_python),
                "returncode": exc.returncode,
            },
        ) from exc
    except OSError as exc:
        raise CollectionError(
            f"Failed to launch external probe using '{resolved_python}': {exc}",
            details={"python_executable": str(resolved_python)},
        ) from exc

    raw_output = proc.stdout
    size_bytes = len(raw_output.encode("utf-8"))
    if size_bytes > MAX_SNAPSHOT_BYTES:
        raise SnapshotSizeLimitError(
            f"External probe output ({size_bytes} bytes) exceeds maximum allowed size "
            f"of {MAX_SNAPSHOT_BYTES} bytes.",
            details={"size_bytes": size_bytes, "max_bytes": MAX_SNAPSHOT_BYTES},
        )

    try:
        parsed = json.loads(raw_output)
    except json.JSONDecodeError as exc:
        raise SnapshotFormatError(
            f"External environment probe returned invalid JSON: {exc.msg}",
            details={"python_executable": str(resolved_python)},
        ) from exc

    if (
        not isinstance(parsed, dict)
        or not isinstance(parsed.get("sections"), dict)
        or not isinstance(parsed.get("completed_sections"), list)
        or not isinstance(parsed.get("errors"), list)
    ):
        raise SnapshotFormatError(
            "External environment probe returned an unexpected payload structure.",
            details={"python_executable": str(resolved_python)},
        )

    errors: list[dict[str, str]] = parsed["errors"]
    if config.strict_optional_collectors and errors:
        first_err = errors[0]
        raise CollectionError(
            f"External collector '{first_err.get('section')}' failed: "
            f"{first_err.get('message')}",
            details={"errors": errors},
        )

    return parsed["sections"], parsed["completed_sections"], errors
