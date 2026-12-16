"""Cross-platform primitives for file locking, timeout guards, sleep/wake detection, and OS data dirs."""
from contextlib import contextmanager
import os
from pathlib import Path
import signal
import sys
import threading
import time

try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - Windows
    _fcntl = None

try:
    import msvcrt as _msvcrt
except ImportError:  # pragma: no cover - POSIX
    _msvcrt = None

_FALLBACK_LOCKS_GUARD = threading.Lock()
_FALLBACK_LOCKS: dict[str, threading.RLock] = {}


def _fallback_lock_for(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _FALLBACK_LOCKS_GUARD:
        lock = _FALLBACK_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _FALLBACK_LOCKS[key] = lock
        return lock


def _open_lock_handle(lock_path: Path):
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(lock_path, flags, 0o600)
    return os.fdopen(fd, "r+b")


def _windows_lock(handle, *, timeout: float = 30.0) -> None:
    """Acquire an exclusive byte-range lock on Windows with bounded retry."""
    handle.seek(0, os.SEEK_END)
    if handle.tell() == 0:
        handle.write(b"\x00")
        handle.flush()
    deadline = time.monotonic() + max(0.1, float(timeout))
    delay = 0.01
    while True:
        handle.seek(0)
        try:
            _msvcrt.locking(handle.fileno(), _msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(0.05, delay * 1.5)


def _windows_unlock(handle) -> None:
    try:
        handle.seek(0)
        _msvcrt.locking(handle.fileno(), _msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


@contextmanager
def advisory_file_lock(path, *, exclusive: bool = True, timeout: float = 30.0):
    """Cross-platform advisory file lock (POSIX fcntl.flock / Windows msvcrt.locking)."""
    lock_path = Path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if _fcntl is not None:
        with _open_lock_handle(lock_path) as handle:
            _fcntl.flock(handle.fileno(), _fcntl.LOCK_EX if exclusive else _fcntl.LOCK_SH)
            try:
                yield
            finally:
                _fcntl.flock(handle.fileno(), _fcntl.LOCK_UN)
        return
    if _msvcrt is not None:
        # Windows msvcrt.locking only supports exclusive byte locks, which safely
        # serializes both shared and exclusive callers across processes and threads.
        thread_lock = _fallback_lock_for(lock_path)
        with thread_lock:
            with _open_lock_handle(lock_path) as handle:
                _windows_lock(handle, timeout=timeout)
                try:
                    yield
                finally:
                    _windows_unlock(handle)
        return
    with _fallback_lock_for(lock_path):
        yield


def supports_sigalrm() -> bool:
    """Return True only on POSIX main thread where SIGALRM + signal.alarm are safe."""
    return (
        hasattr(signal, "SIGALRM")
        and hasattr(signal, "alarm")
        and threading.current_thread() is threading.main_thread()
    )


def install_signal_handlers(on_stop, on_alarm=None) -> None:
    """Install termination and optional alarm signal handlers safely across OSes."""
    if threading.current_thread() is not threading.main_thread():
        return
    for sig_name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, on_stop)
            except (ValueError, OSError):
                pass
    if on_alarm is not None and supports_sigalrm():
        try:
            signal.signal(signal.SIGALRM, on_alarm)
        except (ValueError, OSError):
            pass


@contextmanager
def alarm_guard(seconds: int):
    """Cross-platform per-operation deadline guard.

    Uses POSIX signal.alarm on the main thread; degrades safely to a no-op on Windows
    or non-main threads (where HTTP socket timeouts still bound network I/O).
    """
    secs = int(seconds or 0)
    use_alarm = secs > 0 and supports_sigalrm()
    if use_alarm:
        signal.alarm(secs)
    try:
        yield
    finally:
        if use_alarm:
            signal.alarm(0)


def detect_sleep_wake(
    prev_wall: float,
    now_wall: float,
    prev_mono: float,
    now_mono: float,
    interval: float,
) -> float:
    """Detect a laptop sleep/wake time jump (> max(120s, 2 * interval)).

    Returns the detected elapsed jump in seconds (> 0) if a sleep/wake jump occurred,
    otherwise 0.0. Negative wall-clock adjustments are ignored.
    """
    wall_delta = float(now_wall) - float(prev_wall)
    mono_delta = float(now_mono) - float(prev_mono)
    threshold = max(120.0, 2.0 * float(interval))
    if wall_delta > threshold:
        return wall_delta
    if mono_delta > threshold:
        return mono_delta
    return 0.0


def adjust_schedules_after_wake(
    next_checks: dict,
    wall_delta: float,
    mono_delta: float,
) -> None:
    """Shift monotonic next_checks earlier by the wall-vs-monotonic sleep gap."""
    sleep_gap = max(0.0, float(wall_delta) - max(0.0, float(mono_delta)))
    if sleep_gap <= 0.0:
        return
    for pid in list(next_checks):
        next_checks[pid] = float(next_checks[pid]) - sleep_gap


def _resolve_home(home=None) -> Path:
    if home is not None:
        return Path(home)
    try:
        return Path.home()
    except RuntimeError:
        return Path.cwd()


def default_data_dir(*, platform_name: str | None = None, env=None, home=None) -> Path:
    """Return the OS-standard per-user application data directory."""
    plat = (platform_name or sys.platform).lower()
    env_map = os.environ if env is None else env
    if plat == "darwin":
        return _resolve_home(home) / "Library" / "Application Support" / "OpenReviewTracker"
    if plat.startswith("win"):
        appdata = str(env_map.get("APPDATA") or "").strip()
        if appdata:
            return Path(appdata) / "OpenReviewTracker"
        return _resolve_home(home) / "AppData" / "Roaming" / "OpenReviewTracker"
    xdg = str(env_map.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return Path(xdg) / "openreview-tracker"
    return _resolve_home(home) / ".local" / "share" / "openreview-tracker"
