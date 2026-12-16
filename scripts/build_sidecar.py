#!/usr/bin/env python3
"""Build the standalone PyInstaller sidecar bundle (--onedir by default) for Tauri desktop apps."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
STATIC_MONITOR_DIR = BACKEND_DIR / "app" / "static" / "monitor"
DEFAULT_ONEDIR_OUTPUT = ROOT / "desktop" / "src-tauri" / "resources" / "sidecar"
DEFAULT_ONEFILE_OUTPUT = ROOT / "desktop" / "src-tauri" / "binaries"
SIDECAR_BASE_NAME = "openreview-tracker-server"

HIDDEN_IMPORTS = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "app.desktop_entry",
    "app.monitor_web",
    "app.feishu_worker",
    "app.paper_probe",
    "app.schedule_probe",
    "app.platform_compat",
    "app.runtime_exec",
    "app.version",
    "app.notifiers",
    "app.score_history",
    "app.rebuttal_export",
    "app.account_failover",
    "app.openreview_sessions",
    "tzdata",
    "certifi",
    "email.mime.text",
    "email.mime.multipart",
    "smtplib",
]

EXCLUDED_MODULES = [
    "watchfiles",
    "tkinter",
    "_tkinter",
    "pytest",
    "mypy",
    "pip",
    "setuptools",
    "wheel",
]


def detect_target_triple(explicit: str | None = None) -> str:
    """Detect the Rust/Tauri target triple."""
    if explicit and explicit.strip():
        return explicit.strip()
    for env_key in ("TAURI_ENV_TARGET_TRIPLE", "CARGO_BUILD_TARGET"):
        val = os.getenv(env_key, "").strip()
        if val:
            return val
    try:
        out = subprocess.check_output(["rustc", "-vV"], text=True, stderr=subprocess.DEVNULL)
        for line in out.splitlines():
            if line.startswith("host:"):
                return line.split(":", 1)[1].strip()
    except Exception:
        pass

    sys_plat = sys.platform.lower()
    machine = platform.machine().lower()
    if sys_plat == "darwin":
        arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
        return f"{arch}-apple-darwin"
    if sys_plat.startswith("win"):
        arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
        return f"{arch}-pc-windows-msvc"
    arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
    return f"{arch}-unknown-linux-gnu"


def sidecar_filename(triple: str, *, mode: str = "onedir") -> str:
    ext = ".exe" if "windows" in triple.lower() else ""
    if mode == "onefile":
        return f"{SIDECAR_BASE_NAME}-{triple}{ext}"
    return f"{SIDECAR_BASE_NAME}{ext}"


def _dir_size_bytes(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def build_sidecar(
    *,
    target_triple: str,
    output_dir: Path,
    work_dir: Path,
    python_exe: str,
    static_dir: Path,
    mode: str = "onedir",
) -> Path:
    if not (static_dir / "index.html").is_file():
        raise SystemExit(
            f"Built frontend not found at {static_dir / 'index.html'}. "
            "Run `cd monitor-ui && npm ci && npm run build` first."
        )

    work_dir.mkdir(parents=True, exist_ok=True)

    # Tiny wrapper outside `app` so relative imports inside `app.desktop_entry` resolve cleanly.
    launcher = work_dir / "sidecar_launcher.py"
    launcher.write_text(
        "from app.desktop_entry import main\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n",
        encoding="utf-8",
    )

    is_onefile = mode == "onefile"
    binary_stem = f"{SIDECAR_BASE_NAME}-{target_triple}" if is_onefile else SIDECAR_BASE_NAME
    add_data_arg = f"{static_dir}{os.pathsep}app/static/monitor"
    dist_target = output_dir if is_onefile else (work_dir / "dist")
    dist_target.mkdir(parents=True, exist_ok=True)

    cmd = [
        python_exe,
        "-m",
        "PyInstaller",
        "--onefile" if is_onefile else "--onedir",
        "--noconfirm",
        "--clean",
        "--name",
        binary_stem,
        "--distpath",
        str(dist_target),
        "--workpath",
        str(work_dir / "build"),
        "--specpath",
        str(work_dir / "spec"),
        "--paths",
        str(BACKEND_DIR),
        "--add-data",
        add_data_arg,
        "--collect-data",
        "tzdata",
        "--collect-data",
        "certifi",
    ]
    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    for mod in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(launcher))

    print(f"Building {mode} sidecar for target {target_triple}...")
    subprocess.run(cmd, check=True, cwd=str(ROOT))

    exe_name = sidecar_filename(target_triple, mode=mode)
    if is_onefile:
        artifact = output_dir / exe_name
        if not artifact.is_file():
            raise SystemExit(f"Expected sidecar binary was not created: {artifact}")
    else:
        built_dir = dist_target / binary_stem
        if not (built_dir / exe_name).is_file():
            raise SystemExit(f"Expected onedir sidecar executable was not created: {built_dir / exe_name}")
        if output_dir.exists():
            shutil.rmtree(output_dir)
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(built_dir, output_dir, symlinks=True)
        (output_dir / ".gitkeep").write_text("", encoding="utf-8")
        artifact = output_dir / exe_name

    if "windows" not in target_triple.lower():
        artifact.chmod(artifact.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    total_mib = _dir_size_bytes(artifact if is_onefile else output_dir) / (1024 * 1024)
    print(f"Sidecar ready ({mode}): {artifact} ({total_mib:.1f} MiB total)")
    return artifact


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build OpenReview Tracker PyInstaller sidecar")
    parser.add_argument("--target", default="", help="Override Rust target triple")
    parser.add_argument(
        "--mode",
        choices=("onedir", "onefile"),
        default="onedir",
        help="PyInstaller packaging mode (default: onedir for instant zero-extract startup)",
    )
    parser.add_argument(
        "--output-dir",
        default="",
        help="Output directory (defaults to desktop/src-tauri/resources/sidecar for onedir)",
    )
    parser.add_argument(
        "--work-dir",
        default=str(ROOT / "build" / "sidecar"),
        help="Temporary PyInstaller build/spec directory",
    )
    parser.add_argument(
        "--static-dir",
        default=str(STATIC_MONITOR_DIR),
        help="Built monitor-ui static assets directory",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python executable with backend deps + PyInstaller installed",
    )
    parser.add_argument(
        "--keep-work-dir",
        action="store_true",
        help="Keep intermediate PyInstaller build/spec directory after build",
    )
    args = parser.parse_args(argv)

    triple = detect_target_triple(args.target)
    output_dir = (
        Path(args.output_dir).resolve()
        if args.output_dir
        else (DEFAULT_ONEFILE_OUTPUT if args.mode == "onefile" else DEFAULT_ONEDIR_OUTPUT)
    )
    work_dir = Path(args.work_dir).resolve()
    try:
        build_sidecar(
            target_triple=triple,
            output_dir=output_dir,
            work_dir=work_dir,
            python_exe=args.python,
            static_dir=Path(args.static_dir).resolve(),
            mode=args.mode,
        )
    finally:
        if not args.keep_work_dir and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
