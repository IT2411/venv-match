"""Optional [project] extra dependency loader raising MissingExtraError."""

import importlib
import sys
from typing import Any

from venv_match.exceptions import MissingExtraError


def require_packaging() -> tuple[Any, Any, Any, Any]:
    """Import packaging Requirement, SpecifierSet, Version, and Marker or raise MissingExtraError."""
    try:
        from packaging.markers import Marker
        from packaging.requirements import Requirement
        from packaging.specifiers import SpecifierSet
        from packaging.version import Version
    except ImportError as exc:
        raise MissingExtraError(
            "Static project manifest inspection requires optional dependencies. "
            'Install them with: pip install "venv-match[project]"',
            details={"extra": "project", "missing_package": "packaging"},
        ) from exc
    return Requirement, SpecifierSet, Version, Marker


def require_tomllib() -> Any:
    """Return stdlib tomllib (Python 3.11+) or tomli (Python 3.10) or raise MissingExtraError."""
    if sys.version_info >= (3, 11):
        return importlib.import_module("tomllib")
    try:
        return importlib.import_module("tomli")
    except ImportError as exc:
        raise MissingExtraError(
            "Parsing pyproject.toml on Python 3.10 requires optional dependencies. "
            'Install them with: pip install "venv-match[project]"',
            details={"extra": "project", "missing_package": "tomli"},
        ) from exc
