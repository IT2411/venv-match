"""Provider registry and workspace-wide multi-ecosystem snapshot orchestration."""

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from venv_match.config import CaptureConfig
from venv_match.exceptions import CollectionError
from venv_match.providers.base import EnvProvider, ProviderDetection, ProviderSnapshot
from venv_match.providers.conda_provider import CondaProvider
from venv_match.providers.container_provider import ContainerAndNixProvider
from venv_match.providers.go_provider import GoProvider
from venv_match.providers.jvm_provider import JvmProvider
from venv_match.providers.node_provider import NodeProvider
from venv_match.providers.python_provider import PythonVenvProvider
from venv_match.providers.ruby_provider import RubyProvider
from venv_match.providers.rust_provider import RustProvider
from venv_match.schema import EXTENSION_NAMESPACE_RE
from venv_match.snapshot import Snapshot, capture


class ProviderRegistry:
    """Registry managing built-in and custom ecosystem environment providers."""

    def __init__(self) -> None:
        self._providers: dict[str, EnvProvider] = {}

    def register(self, provider: EnvProvider, *, replace: bool = False) -> None:
        """Register an EnvProvider by its unique ecosystem slug."""
        if not isinstance(provider, EnvProvider):
            raise TypeError("Provider must implement the EnvProvider protocol.")
        slug = provider.ecosystem
        if not EXTENSION_NAMESPACE_RE.match(slug):
            raise ValueError(
                f"Invalid provider ecosystem slug '{slug}'. "
                "Must match '^[a-z][a-z0-9_]{1,63}$'."
            )
        if slug in self._providers and not replace:
            raise ValueError(
                f"Provider for ecosystem '{slug}' is already registered. "
                "Pass replace=True to override it."
            )
        self._providers[slug] = provider

    def get(self, ecosystem: str) -> EnvProvider:
        """Return the registered provider for the given ecosystem slug."""
        if ecosystem not in self._providers:
            known = ", ".join(sorted(self._providers.keys()))
            raise CollectionError(
                f"Unknown ecosystem provider '{ecosystem}'. Registered providers: {known or '<none>'}.",
                details={
                    "ecosystem": ecosystem,
                    "registered": sorted(self._providers.keys()),
                },
            )
        return self._providers[ecosystem]

    def list_ecosystems(self) -> tuple[str, ...]:
        """Return sorted ecosystem slugs registered in this registry."""
        return tuple(sorted(self._providers.keys()))

    def list_providers(self) -> tuple[EnvProvider, ...]:
        """Return registered providers sorted by ecosystem slug."""
        return tuple(self._providers[slug] for slug in sorted(self._providers.keys()))

    def detect_all(
        self,
        workspace_path: Path | str = ".",
        *,
        ecosystems: Iterable[str] | None = None,
    ) -> tuple[ProviderDetection, ...]:
        """Run read-only detection across all (or selected) registered providers."""
        root = Path(workspace_path)
        if not root.exists() or not root.is_dir():
            raise CollectionError(
                f"Workspace directory not found: '{root}'.",
                details={"workspace_path": str(root)},
            )

        selected_slugs = (
            tuple(sorted(set(ecosystems)))
            if ecosystems is not None
            else self.list_ecosystems()
        )
        detections: list[ProviderDetection] = []
        for slug in selected_slugs:
            provider = self.get(slug)
            detections.append(provider.detect(root))
        return tuple(detections)

    def capture_workspace(
        self,
        workspace_path: Path | str = ".",
        *,
        ecosystems: Iterable[str] | None = None,
        capture_config: CaptureConfig | None = None,
        extra_extensions: Mapping[str, Mapping[str, Any]] | None = None,
        probe_timeout_seconds: float = 15.0,
    ) -> Snapshot:
        """Capture a unified Schema 1.1 Snapshot for a polyglot workspace."""
        root = Path(workspace_path)
        detections = self.detect_all(root, ecosystems=ecosystems)

        extensions: dict[str, dict[str, Any]] = {}
        if extra_extensions:
            for k, v in extra_extensions.items():
                extensions[k] = dict(v)

        explicit_selection = ecosystems is not None
        for det in detections:
            if not det.detected and not explicit_selection:
                continue
            provider = self.get(det.ecosystem)
            try:
                prov_snap: ProviderSnapshot = provider.capture(
                    root,
                    timeout_seconds=probe_timeout_seconds,
                )
                extensions[prov_snap.ecosystem] = prov_snap.to_extension_payload()
            except Exception as exc:
                extensions[det.ecosystem] = {
                    "schema_version": "1.0",
                    "runtime": {},
                    "packages": {},
                    "metadata": {"root_path": str(root.resolve())},
                    "errors": [str(exc) or type(exc).__name__],
                }

        base_cfg = capture_config if capture_config is not None else CaptureConfig()
        merged_extensions = dict(base_cfg.extensions) if base_cfg.extensions else {}
        merged_extensions.update(extensions)

        final_cfg = CaptureConfig(
            include_packages=base_cfg.include_packages,
            include_platform=base_cfg.include_platform,
            include_runtime=base_cfg.include_runtime,
            env_vars=base_cfg.env_vars,
            include_env_values=base_cfg.include_env_values,
            strict_optional_collectors=base_cfg.strict_optional_collectors,
            target_env=base_cfg.target_env,
            python_executable=base_cfg.python_executable,
            probe_timeout_seconds=base_cfg.probe_timeout_seconds,
            extensions=merged_extensions if merged_extensions else None,
        )
        return capture(final_cfg)


def build_default_registry() -> ProviderRegistry:
    """Create a ProviderRegistry populated with all built-in ecosystem providers."""
    reg = ProviderRegistry()
    reg.register(PythonVenvProvider())
    reg.register(CondaProvider())
    reg.register(NodeProvider())
    reg.register(RustProvider())
    reg.register(GoProvider())
    reg.register(RubyProvider())
    reg.register(JvmProvider())
    reg.register(ContainerAndNixProvider())
    return reg


default_registry: ProviderRegistry = build_default_registry()


def detect_environments(
    workspace_path: Path | str = ".",
    *,
    ecosystems: Iterable[str] | None = None,
) -> tuple[ProviderDetection, ...]:
    """Detect active runtime/virtual environments in a workspace directory."""
    return default_registry.detect_all(workspace_path, ecosystems=ecosystems)


def capture_workspace(
    workspace_path: Path | str = ".",
    *,
    ecosystems: Iterable[str] | None = None,
    capture_config: CaptureConfig | None = None,
    extra_extensions: Mapping[str, Mapping[str, Any]] | None = None,
    probe_timeout_seconds: float = 15.0,
) -> Snapshot:
    """Capture a unified polyglot workspace snapshot using the default provider registry."""
    return default_registry.capture_workspace(
        workspace_path,
        ecosystems=ecosystems,
        capture_config=capture_config,
        extra_extensions=extra_extensions,
        probe_timeout_seconds=probe_timeout_seconds,
    )
