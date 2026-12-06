"""100% static project manifest parsers (zero code execution) for FR-03."""

import ast
import configparser
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from venv_match.exceptions import SnapshotFormatError
from venv_match.project._compat import require_packaging, require_tomllib
from venv_match.schema import normalize_package_name

_POETRY_CARET_RE = re.compile(r"^\^(\d+)(?:\.(\d+))?(?:\.(\d+))?$")
_POETRY_TILDE_RE = re.compile(r"^~(\d+)(?:\.(\d+))?(?:\.(\d+))?$")
_INLINE_COMMENT_RE = re.compile(r"(?:^|\s+)#.*$")


@dataclass(frozen=True)
class ManifestEntry:
    """A single statically parsed dependency requirement from a project manifest."""

    name: str
    raw_spec: str
    specifier: str
    marker: str | None
    extras: tuple[str, ...]
    source_file: str
    group: str = "default"
    is_constraint: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "raw_spec": self.raw_spec,
            "specifier": self.specifier,
            "marker": self.marker,
            "extras": list(self.extras),
            "source_file": self.source_file,
            "group": self.group,
            "is_constraint": self.is_constraint,
        }


@dataclass(frozen=True)
class ManifestWarning:
    """Structured warning produced while statically inspecting project manifests."""

    code: str
    source_file: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "source_file": self.source_file,
            "message": self.message,
        }


@dataclass(frozen=True)
class ProjectManifest:
    """Aggregated static dependency metadata extracted from a Python project directory."""

    project_path: Path
    requires_python: str | None
    entries: tuple[ManifestEntry, ...]
    source_files: tuple[str, ...]
    warnings: tuple[ManifestWarning, ...]
    has_dynamic_setup: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_path": str(self.project_path),
            "requires_python": self.requires_python,
            "entries": [e.to_dict() for e in self.entries],
            "source_files": list(self.source_files),
            "warnings": [w.to_dict() for w in self.warnings],
            "has_dynamic_setup": self.has_dynamic_setup,
        }


def _poetry_constraint_to_pep440(raw: str) -> str:
    """Best-effort conversion of Poetry ^ and ~ constraints into PEP 440 specifiers."""
    cleaned = raw.strip()
    if cleaned == "*":
        return ""
    m_caret = _POETRY_CARET_RE.match(cleaned)
    if m_caret:
        major = int(m_caret.group(1))
        minor = int(m_caret.group(2)) if m_caret.group(2) is not None else 0
        patch = int(m_caret.group(3)) if m_caret.group(3) is not None else 0
        if major > 0:
            upper = f"{major + 1}.0.0"
        elif minor > 0:
            upper = f"0.{minor + 1}.0"
        else:
            upper = f"0.0.{patch + 1}"
        return f">={major}.{minor}.{patch},<{upper}"

    m_tilde = _POETRY_TILDE_RE.match(cleaned)
    if m_tilde:
        major = int(m_tilde.group(1))
        minor_s = m_tilde.group(2)
        patch_s = m_tilde.group(3)
        if minor_s is None:
            return f">={major}.0.0,<{major + 1}.0.0"
        minor = int(minor_s)
        patch = int(patch_s) if patch_s is not None else 0
        return f">={major}.{minor}.{patch},<{major}.{minor + 1}.0"

    return cleaned


def _parse_pep508_line(
    raw_spec: str,
    *,
    source_file: str,
    group: str,
    is_constraint: bool = False,
) -> tuple[ManifestEntry | None, ManifestWarning | None]:
    Requirement, _SpecifierSet, _Version, _Marker = require_packaging()
    cleaned = raw_spec.strip()
    if not cleaned:
        return None, None
    try:
        req = Requirement(cleaned)
    except Exception as exc:
        return None, ManifestWarning(
            code="VM-MAN-002",
            source_file=source_file,
            message=f"Could not parse requirement '{cleaned}': {exc}",
        )
    return (
        ManifestEntry(
            name=normalize_package_name(req.name),
            raw_spec=cleaned,
            specifier=str(req.specifier),
            marker=str(req.marker) if req.marker is not None else None,
            extras=tuple(sorted(req.extras)),
            source_file=source_file,
            group=group,
            is_constraint=is_constraint,
        ),
        None,
    )


def _parse_pyproject_toml(
    file_path: Path,
    rel_name: str,
    include_groups: set[str] | None,
) -> tuple[str | None, list[ManifestEntry], list[ManifestWarning]]:
    tomllib = require_tomllib()
    entries: list[ManifestEntry] = []
    warnings: list[ManifestWarning] = []
    requires_python: str | None = None

    try:
        data = tomllib.loads(file_path.read_text(encoding="utf-8"))
    except Exception as exc:
        warnings.append(
            ManifestWarning(
                code="VM-MAN-002",
                source_file=rel_name,
                message=f"Failed to parse pyproject.toml: {exc}",
            )
        )
        return None, entries, warnings

    # 1. PEP 621 [project]
    project_tbl = data.get("project")
    if isinstance(project_tbl, dict):
        raw_req_py = project_tbl.get("requires-python")
        if isinstance(raw_req_py, str) and raw_req_py.strip():
            requires_python = raw_req_py.strip()

        raw_deps = project_tbl.get("dependencies", [])
        if isinstance(raw_deps, list):
            for dep in raw_deps:
                if isinstance(dep, str):
                    entry, warn = _parse_pep508_line(
                        dep, source_file=rel_name, group="default"
                    )
                    if entry:
                        entries.append(entry)
                    if warn:
                        warnings.append(warn)

        opt_deps = project_tbl.get("optional-dependencies", {})
        if isinstance(opt_deps, dict):
            for grp_name, grp_list in sorted(opt_deps.items()):
                if include_groups is not None and grp_name not in include_groups:
                    continue
                if isinstance(grp_list, list):
                    for dep in grp_list:
                        if isinstance(dep, str):
                            entry, warn = _parse_pep508_line(
                                dep, source_file=rel_name, group=str(grp_name)
                            )
                            if entry:
                                entries.append(entry)
                            if warn:
                                warnings.append(warn)

    # 2. Best-effort Poetry [tool.poetry]
    poetry_tbl = data.get("tool", {}).get("poetry")
    if isinstance(poetry_tbl, dict):
        poetry_deps = poetry_tbl.get("dependencies", {})
        if isinstance(poetry_deps, dict):
            for pkg_name, spec_val in sorted(poetry_deps.items()):
                if pkg_name.lower() == "python":
                    if isinstance(spec_val, str) and requires_python is None:
                        requires_python = _poetry_constraint_to_pep440(spec_val)
                    continue
                _append_poetry_dep(
                    pkg_name, spec_val, rel_name, "default", entries, warnings
                )

        poetry_groups = poetry_tbl.get("group", {})
        if isinstance(poetry_groups, dict):
            for grp_name, grp_tbl in sorted(poetry_groups.items()):
                if include_groups is not None and grp_name not in include_groups:
                    continue
                if isinstance(grp_tbl, dict) and isinstance(
                    grp_tbl.get("dependencies"), dict
                ):
                    for pkg_name, spec_val in sorted(grp_tbl["dependencies"].items()):
                        _append_poetry_dep(
                            pkg_name,
                            spec_val,
                            rel_name,
                            str(grp_name),
                            entries,
                            warnings,
                        )

    return requires_python, entries, warnings


def _append_poetry_dep(
    pkg_name: str,
    spec_val: Any,
    rel_name: str,
    group: str,
    entries: list[ManifestEntry],
    warnings: list[ManifestWarning],
) -> None:
    raw_ver: str | None = None
    marker: str | None = None
    extras: list[str] = []

    if isinstance(spec_val, str):
        raw_ver = spec_val
    elif isinstance(spec_val, dict):
        if isinstance(spec_val.get("version"), str):
            raw_ver = spec_val["version"]
        if isinstance(spec_val.get("markers"), str):
            marker = spec_val["markers"]
        if isinstance(spec_val.get("python"), str):
            py_c = _poetry_constraint_to_pep440(spec_val["python"])
            py_marker = f"python_version {py_c}" if py_c else None
            if py_marker and marker is None and py_c.startswith("<"):
                marker = f'python_version < "{py_c[1:]}"'
        if isinstance(spec_val.get("extras"), list):
            extras = [str(x) for x in spec_val["extras"]]
    else:
        return

    pep440_spec = _poetry_constraint_to_pep440(raw_ver) if raw_ver else ""
    extra_part = f"[{','.join(extras)}]" if extras else ""
    combined = f"{pkg_name}{extra_part}{pep440_spec}"
    if marker:
        combined = f"{combined}; {marker}"

    entry, warn = _parse_pep508_line(combined, source_file=rel_name, group=group)
    if entry:
        entries.append(entry)
    if warn:
        warnings.append(warn)


def _resolve_safe_include(root_dir: Path, current_file: Path, rel_target: str) -> Path:
    """Resolve -r / -c include target and enforce strict root path-traversal protection."""
    candidate = (current_file.parent / rel_target).resolve()
    root_resolved = root_dir.resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise SnapshotFormatError(
            f"Path traversal blocked in requirements include '{rel_target}' "
            f"(resolves outside project root '{root_resolved}').",
            details={"include": rel_target, "project_root": str(root_resolved)},
        ) from exc
    return candidate


def _parse_requirements_file(
    root_dir: Path,
    file_path: Path,
    *,
    group: str,
    is_constraint: bool,
    visited: set[Path],
    entries: list[ManifestEntry],
    warnings: list[ManifestWarning],
    source_files: list[str],
) -> None:
    resolved = file_path.resolve()
    if resolved in visited:
        rel_name = str(resolved.relative_to(root_dir.resolve()))
        warnings.append(
            ManifestWarning(
                code="VM-MAN-003",
                source_file=rel_name,
                message=f"Circular requirements include detected for '{rel_name}'; skipping cycle.",
            )
        )
        return

    visited.add(resolved)
    rel_name = str(resolved.relative_to(root_dir.resolve()))
    if rel_name not in source_files:
        source_files.append(rel_name)

    try:
        lines = resolved.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        warnings.append(
            ManifestWarning(
                code="VM-MAN-002",
                source_file=rel_name,
                message=f"Could not read requirements file '{rel_name}': {exc}",
            )
        )
        return

    for raw_line in lines:
        cleaned = _INLINE_COMMENT_RE.sub("", raw_line).strip()
        if not cleaned:
            continue

        if cleaned.startswith(("-r ", "--requirement ", "-c ", "--constraint ")):
            parts = cleaned.split(maxsplit=1)
            flag = parts[0]
            inc_target = parts[1].strip() if len(parts) > 1 else ""
            inc_is_constraint = is_constraint or flag in ("-c", "--constraint")
            inc_path = _resolve_safe_include(root_dir, resolved, inc_target)
            if not inc_path.is_file():
                warnings.append(
                    ManifestWarning(
                        code="VM-MAN-002",
                        source_file=rel_name,
                        message=f"Included file '{inc_target}' does not exist.",
                    )
                )
                continue
            _parse_requirements_file(
                root_dir,
                inc_path,
                group=group,
                is_constraint=inc_is_constraint,
                visited=visited,
                entries=entries,
                warnings=warnings,
                source_files=source_files,
            )
            continue

        if cleaned.startswith("-") or cleaned.startswith(
            ("git+", "hg+", "svn+", "bzr+", "http://", "https://", "file://")
        ):
            warnings.append(
                ManifestWarning(
                    code="VM-MAN-004",
                    source_file=rel_name,
                    message=f"Unsupported pip option or VCS/URL entry recorded as warning: '{cleaned}'.",
                )
            )
            continue

        entry, warn = _parse_pep508_line(
            cleaned,
            source_file=rel_name,
            group=group,
            is_constraint=is_constraint,
        )
        if entry:
            entries.append(entry)
        if warn:
            warnings.append(warn)


def _parse_setup_cfg(
    file_path: Path,
    rel_name: str,
    include_groups: set[str] | None,
) -> tuple[str | None, list[ManifestEntry], list[ManifestWarning]]:
    parser = configparser.ConfigParser()
    entries: list[ManifestEntry] = []
    warnings: list[ManifestWarning] = []
    requires_python: str | None = None

    try:
        parser.read(file_path, encoding="utf-8")
    except Exception as exc:
        warnings.append(
            ManifestWarning(
                code="VM-MAN-002",
                source_file=rel_name,
                message=f"Failed to parse setup.cfg: {exc}",
            )
        )
        return None, entries, warnings

    if parser.has_section("options"):
        raw_py = parser.get("options", "python_requires", fallback="").strip()
        if raw_py:
            requires_python = raw_py
        raw_req = parser.get("options", "install_requires", fallback="")
        for line in raw_req.splitlines():
            cleaned = line.strip()
            if not cleaned or cleaned.startswith("#"):
                continue
            entry, warn = _parse_pep508_line(
                cleaned, source_file=rel_name, group="default"
            )
            if entry:
                entries.append(entry)
            if warn:
                warnings.append(warn)

    if parser.has_section("options.extras_require"):
        for grp_name, raw_val in sorted(parser.items("options.extras_require")):
            if include_groups is not None and grp_name not in include_groups:
                continue
            for line in raw_val.splitlines():
                cleaned = line.strip()
                if not cleaned or cleaned.startswith("#"):
                    continue
                entry, warn = _parse_pep508_line(
                    cleaned, source_file=rel_name, group=grp_name
                )
                if entry:
                    entries.append(entry)
                if warn:
                    warnings.append(warn)

    return requires_python, entries, warnings


def _parse_setup_py_ast(
    file_path: Path,
    rel_name: str,
) -> tuple[str | None, list[ManifestEntry], list[ManifestWarning], bool]:
    """Statically parse setup.py using stdlib AST ONLY (never executes Python code)."""
    entries: list[ManifestEntry] = []
    warnings: list[ManifestWarning] = [
        ManifestWarning(
            code="VM-MAN-001",
            source_file=rel_name,
            message=(
                "setup.py is inspected statically via AST without code execution; "
                "dynamically computed dependencies may be incomplete."
            ),
        )
    ]
    requires_python: str | None = None

    try:
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=rel_name)
    except SyntaxError as exc:
        warnings.append(
            ManifestWarning(
                code="VM-MAN-002",
                source_file=rel_name,
                message=f"Could not AST-parse setup.py: {exc}",
            )
        )
        return None, entries, warnings, True

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func_name = ""
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr
            if func_name != "setup":
                continue
            for kw in node.keywords:
                if kw.arg == "python_requires" and isinstance(kw.value, ast.Constant):
                    if isinstance(kw.value.value, str) and kw.value.value.strip():
                        requires_python = kw.value.value.strip()
                elif kw.arg == "install_requires" and isinstance(
                    kw.value, (ast.List, ast.Tuple)
                ):
                    for elt in kw.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            entry, warn = _parse_pep508_line(
                                elt.value, source_file=rel_name, group="default"
                            )
                            if entry:
                                entries.append(entry)
                            if warn:
                                warnings.append(warn)

    return requires_python, entries, warnings, True


def inspect_project(
    project_path: Path | str,
    *,
    include_groups: Sequence[str] | None = None,
) -> ProjectManifest:
    """Statically inspect Python project dependency manifests without executing any code."""
    require_packaging()
    root = Path(project_path)
    if not root.exists() or not root.is_dir():
        raise SnapshotFormatError(
            f"Project directory not found: '{root}'.",
            details={"project_path": str(root)},
        )

    groups_filter: set[str] | None = (
        {g.strip() for g in include_groups} if include_groups is not None else None
    )

    requires_python: str | None = None
    entries: list[ManifestEntry] = []
    warnings: list[ManifestWarning] = []
    source_files: list[str] = []
    has_dynamic_setup = False

    # 1. pyproject.toml
    pyproject_file = root / "pyproject.toml"
    if pyproject_file.is_file():
        source_files.append("pyproject.toml")
        py_req, pp_entries, pp_warns = _parse_pyproject_toml(
            pyproject_file, "pyproject.toml", groups_filter
        )
        if py_req and requires_python is None:
            requires_python = py_req
        entries.extend(pp_entries)
        warnings.extend(pp_warns)

    # 2. setup.cfg
    setup_cfg = root / "setup.cfg"
    if setup_cfg.is_file():
        source_files.append("setup.cfg")
        py_req, cfg_entries, cfg_warns = _parse_setup_cfg(
            setup_cfg, "setup.cfg", groups_filter
        )
        if py_req and requires_python is None:
            requires_python = py_req
        entries.extend(cfg_entries)
        warnings.extend(cfg_warns)

    # 3. setup.py (AST-only, zero execution)
    setup_py = root / "setup.py"
    if setup_py.is_file():
        source_files.append("setup.py")
        py_req, py_entries, py_warns, dynamic = _parse_setup_py_ast(
            setup_py, "setup.py"
        )
        if py_req and requires_python is None:
            requires_python = py_req
        entries.extend(py_entries)
        warnings.extend(py_warns)
        has_dynamic_setup = dynamic

    # 4. requirements.txt (and requirements-*.txt if root requirements.txt exists)
    req_txt = root / "requirements.txt"
    if req_txt.is_file():
        _parse_requirements_file(
            root,
            req_txt,
            group="default",
            is_constraint=False,
            visited=set(),
            entries=entries,
            warnings=warnings,
            source_files=source_files,
        )

    entries.sort(key=lambda e: (e.group, e.name, e.source_file, e.raw_spec))

    return ProjectManifest(
        project_path=root,
        requires_python=requires_python,
        entries=tuple(entries),
        source_files=tuple(source_files),
        warnings=tuple(warnings),
        has_dynamic_setup=has_dynamic_setup,
    )
