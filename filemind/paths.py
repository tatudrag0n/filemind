"""OS差分の吸収 (Windows / Linux / macOS)."""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path


def is_windows() -> bool:
    return os.name == "nt"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def is_macos() -> bool:
    return sys.platform == "darwin"


def home() -> Path:
    return Path.home()


def default_watch_dir() -> Path:
    """既定の整理対象。OSごとの「ダウンロード」を探す。

    見つからなくてもホーム直下には落とさない（ホーム全体が整理対象になる事故防止）。
    その場合は ``~/Downloads`` を返し、存在しないことは doctor が案内する。
    """
    candidates = ["Downloads", "ダウンロード", "ダウンロード (Downloads)"]
    for name in candidates:
        p = Path.home() / name
        if p.is_dir():
            return p
    return Path.home() / "Downloads"


def data_dir() -> Path:
    """状態保存先。FILEMIND_HOME で上書きできる。"""
    env = os.environ.get("FILEMIND_HOME")
    if env:
        return Path(env).expanduser()
    if is_windows():
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "FileMind"
    if is_macos():
        return Path.home() / "Library" / "Application Support" / "FileMind"
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "filemind"


def config_dir() -> Path:
    env = os.environ.get("FILEMIND_CONFIG")
    if env:
        return Path(env).expanduser().parent
    if is_windows():
        base = os.environ.get("APPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Roaming") / "FileMind"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "filemind"


def setup_console() -> None:
    """コンソール出力を UTF-8 にする (Windows の cp932 対策 / Linux では無害)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass
    if is_windows():
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - 表示だけの問題なので握りつぶす
            pass


def platform_summary() -> str:
    return f"{platform.system()} {platform.release()} / Python {platform.python_version()} / {platform.machine()}"


def path_key(path: Path) -> str:
    """OSごとの大文字小文字差を吸収した比較キー."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path.absolute()
    text = str(resolved)
    return text.lower() if is_windows() else text


def same_path(a: Path, b: Path) -> bool:
    return path_key(a) == path_key(b)


def is_relative_to(path: Path, parent: Path) -> bool:
    try:
        return Path(path_key(path)).is_relative_to(Path(path_key(parent)))
    except (ValueError, OSError):
        return False
