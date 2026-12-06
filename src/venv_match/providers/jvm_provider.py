"""Built-in JVM (Java / Kotlin / Maven / Gradle / SDKMAN) provider (zero-dep, read-only)."""

from pathlib import Path
from typing import Any

from venv_match.providers.base import (
    ProviderDetection,
    ProviderSnapshot,
    find_executable,
    run_probe_command,
)

_JVM_MARKERS: tuple[str, ...] = (
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    ".sdkmanrc",
    ".java-version",
)


def _parse_sdkmanrc(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    if not path.is_file():
        return pins
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if "=" in line:
                k, v = line.split("=", 1)
                if k.strip() and v.strip():
                    pins[k.strip()] = v.strip()
    except OSError:
        pass
    return dict(sorted(pins.items()))


class JvmProvider:
    """EnvProvider for Java / Kotlin / Maven / Gradle / SDKMAN environments."""

    ecosystem: str = "jvm"
    display_name: str = "JVM (Java / Maven / Gradle) Environment"

    def detect(self, workspace_path: Path) -> ProviderDetection:
        root = workspace_path.resolve()
        markers = tuple(m for m in _JVM_MARKERS if (root / m).is_file())
        manager: str | None = None
        if (root / "build.gradle").is_file() or (root / "build.gradle.kts").is_file():
            manager = "gradle"
        elif (root / "pom.xml").is_file():
            manager = "maven"
        elif (root / ".sdkmanrc").is_file():
            manager = "sdkman"

        return ProviderDetection(
            ecosystem=self.ecosystem,
            display_name=self.display_name,
            detected=bool(markers),
            root_path=root,
            runtime_manager=manager,
            markers_found=markers,
        )

    def capture(
        self,
        workspace_path: Path,
        *,
        timeout_seconds: float = 15.0,
    ) -> ProviderSnapshot:
        root = workspace_path.resolve()
        det = self.detect(root)
        runtime: dict[str, Any] = {
            "java_version": None,
            "build_tool": det.runtime_manager,
            "build_tool_version": None,
        }
        errors: list[str] = []

        java_exe = find_executable(("java",))
        if java_exe:
            ok, out, err = run_probe_command(
                [java_exe, "-version"], cwd=root, timeout_seconds=timeout_seconds
            )
            # `java -version` prints to stderr on standard OpenJDK/Oracle JDK
            combined = out or err
            if ok and combined:
                runtime["java_version"] = combined.splitlines()[0].strip()

        if det.runtime_manager == "maven":
            mvn_exe = find_executable(("mvn",))
            if mvn_exe:
                ok, out, _err = run_probe_command(
                    [mvn_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
                )
                if ok and out:
                    runtime["build_tool_version"] = out.splitlines()[0].strip()
        elif det.runtime_manager == "gradle":
            gradle_exe = find_executable(("gradle",))
            if gradle_exe:
                ok, out, _err = run_probe_command(
                    [gradle_exe, "--version"], cwd=root, timeout_seconds=timeout_seconds
                )
                if ok and out:
                    for line in out.splitlines():
                        if line.strip().startswith("Gradle "):
                            runtime["build_tool_version"] = line.strip()
                            break

        sdk_pins = _parse_sdkmanrc(root / ".sdkmanrc")
        java_pin: str | None = None
        if (root / ".java-version").is_file():
            try:
                java_pin = (root / ".java-version").read_text(
                    encoding="utf-8"
                ).strip() or None
            except OSError:
                pass

        metadata: dict[str, Any] = {
            "markers_found": list(det.markers_found),
            "java_version_pin": java_pin,
        }
        return ProviderSnapshot(
            ecosystem=self.ecosystem,
            schema_version="1.0",
            runtime=runtime,
            packages=sdk_pins,
            metadata=metadata,
            errors=tuple(errors),
        )
