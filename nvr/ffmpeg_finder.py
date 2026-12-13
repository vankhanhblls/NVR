import glob
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from .database import BASE_DIR, get_db, log_event

_cached_info: Optional[Dict[str, Any]] = None


def _verify_ffmpeg(exe_path: str) -> Optional[Dict[str, Any]]:
    """Run `ffmpeg -version` to verify the binary works and extract version info."""
    if not exe_path or not os.path.isfile(exe_path):
        return None
    try:
        res = subprocess.run(
            [exe_path, "-version"],
            capture_output=True,
            text=True,
            timeout=4,
        )
        if res.returncode == 0 and "ffmpeg version" in res.stdout.lower():
            first_line = res.stdout.splitlines()[0].strip()
            return {
                "available": True,
                "path": os.path.abspath(exe_path),
                "version": first_line,
                "os": platform.system(),
            }
    except Exception:
        pass
    return None


def detect_ffmpeg(custom_path: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
    """Auto-detect FFmpeg binary across Windows and Linux common locations + PATH."""
    global _cached_info
    if _cached_info and not force and not custom_path:
        return _cached_info

    candidates = []

    # 1. Explicit custom path or saved DB setting
    if custom_path:
        candidates.append(custom_path.strip())
    else:
        try:
            with get_db() as conn:
                row = conn.execute("SELECT value FROM settings WHERE key = 'ffmpeg_path'").fetchone()
                if row and row["value"]:
                    candidates.append(row["value"].strip())
        except Exception:
            pass

    # 2. System PATH
    which_ff = shutil.which("ffmpeg")
    if which_ff:
        candidates.append(which_ff)

    sys_os = platform.system().lower()
    if sys_os == "windows":
        candidates.extend([
            str(BASE_DIR / "ffmpeg" / "bin" / "ffmpeg.exe"),
            str(BASE_DIR / "bin" / "ffmpeg.exe"),
            str(BASE_DIR / "ffmpeg.exe"),
            r"C:\ffmpeg\bin\ffmpeg.exe",
            r"D:\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
            r"C:\ProgramData\chocolatey\bin\ffmpeg.exe",
            os.path.expandvars(r"%USERPROFILE%\scoop\shims\ffmpeg.exe"),
        ])
        # WinGet packages glob
        winget_glob = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\*FFmpeg*\*\bin\ffmpeg.exe")
        candidates.extend(glob.glob(winget_glob))
    else:
        # Linux / macOS
        candidates.extend([
            str(BASE_DIR / "ffmpeg" / "bin" / "ffmpeg"),
            str(BASE_DIR / "bin" / "ffmpeg"),
            "/usr/bin/ffmpeg",
            "/usr/local/bin/ffmpeg",
            "/snap/bin/ffmpeg",
            "/opt/ffmpeg/bin/ffmpeg",
            "/usr/lib/jellyfin-ffmpeg/ffmpeg",
            os.path.expanduser("~/.local/bin/ffmpeg"),
        ])

    seen = set()
    for path in candidates:
        if not path or path in seen:
            continue
        seen.add(path)
        info = _verify_ffmpeg(path)
        if info:
            _cached_info = info
            return info

    _cached_info = {
        "available": False,
        "path": "",
        "version": "Không tìm thấy FFmpeg",
        "os": platform.system(),
    }
    return _cached_info


def get_ffmpeg_path() -> Optional[str]:
    info = detect_ffmpeg()
    return info["path"] if info["available"] else None


def detect_video_codec(file_path: str) -> str:
    """Detect video codec (e.g. 'hevc', 'h264') of a media file using ffmpeg."""
    ffmpeg_exe = get_ffmpeg_path()
    if not ffmpeg_exe or not os.path.isfile(file_path):
        return "unknown"
    try:
        res = subprocess.run(
            [ffmpeg_exe, "-i", file_path],
            capture_output=True,
            text=True,
            timeout=4,
        )
        out = (res.stderr or "").lower()
        if "video: hevc" in out or "video: h265" in out:
            return "hevc"
        if "video: h264" in out:
            return "h264"
    except Exception:
        pass
    return "unknown"


def save_ffmpeg_path(path: str) -> Dict[str, Any]:
    info = detect_ffmpeg(custom_path=path, force=True)
    if path and not info["available"]:
        raise ValueError(f"Không tìm thấy tệp thực thi FFmpeg hợp lệ tại: {path}")
    with get_db() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('ffmpeg_path', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (info["path"] if info["available"] else "",),
        )
    log_event("system", f"Cập nhật FFmpeg Engine: {info['path'] or 'Auto-detect'}", severity="info")
    return info
