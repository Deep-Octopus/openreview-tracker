"""Subprocess command builder and static asset resolver supporting PyInstaller frozen binaries."""
import os
from pathlib import Path
import sys


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller (or similar) frozen executable."""
    return bool(getattr(sys, "frozen", False))


def build_subcommand(subcmd: str, module_name: str, *args: str) -> list[str]:
    """Build a child command that works both in normal Python and PyInstaller frozen mode."""
    str_args = [str(arg) for arg in args]
    if is_frozen():
        return [sys.executable, "--subcommand", subcmd, *str_args]
    return [sys.executable, "-m", module_name, *str_args]


def resolve_static_monitor_dir(explicit_dir=None, *, base_file=None) -> Path:
    """Resolve the built monitor-ui static directory for dev, Docker, and frozen bundles."""
    if explicit_dir is not None:
        return Path(explicit_dir)
    env_dir = os.getenv("MONITOR_STATIC_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    meipass = getattr(sys, "_MEIPASS", None)
    if is_frozen() and meipass:
        primary = Path(meipass) / "app" / "static" / "monitor"
        if primary.exists():
            return primary
        fallback = Path(meipass) / "static" / "monitor"
        if fallback.exists():
            return fallback
        return primary
    anchor = Path(base_file).resolve().parent if base_file is not None else Path(__file__).resolve().parent
    return anchor / "static" / "monitor"
