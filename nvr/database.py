import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "nvr.db"
DEFAULT_STORAGE_DIR = DATA_DIR / "recordings"
DEFAULT_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
SNAPSHOT_DIR = DATA_DIR / "snapshots"
SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)


def hash_password(password: str, salt: Optional[str] = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, hex_hash = stored.split("$", 1)
        expected = hash_password(password, salt).split("$", 1)[1]
        return hmac.compare_digest(expected, hex_hash)
    except Exception:
        return False


@contextmanager
def get_db():
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'admin',
                full_name TEXT DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS cameras (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel INTEGER UNIQUE NOT NULL,
                name TEXT NOT NULL,
                protocol TEXT NOT NULL DEFAULT 'RTSP',
                ip TEXT DEFAULT '',
                port INTEGER DEFAULT 554,
                username TEXT DEFAULT 'admin',
                password TEXT DEFAULT '',
                rtsp_url TEXT NOT NULL,
                sub_rtsp_url TEXT DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                record_mode TEXT NOT NULL DEFAULT 'continuous',
                motion_sensitivity INTEGER NOT NULL DEFAULT 60,
                ptz_enabled INTEGER NOT NULL DEFAULT 0,
                resolution TEXT DEFAULT '1920x1080',
                fps INTEGER DEFAULT 25,
                status TEXT DEFAULT 'offline',
                is_recording INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS storage_pools (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                path TEXT UNIQUE NOT NULL,
                device TEXT DEFAULT '',
                mountpoint TEXT DEFAULT '',
                fstype TEXT DEFAULT '',
                max_usage_percent INTEGER NOT NULL DEFAULT 90,
                overwrite_policy TEXT NOT NULL DEFAULT 'overwrite',
                is_active INTEGER NOT NULL DEFAULT 1,
                priority INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS recordings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                camera_id INTEGER NOT NULL,
                channel INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                duration_sec INTEGER NOT NULL DEFAULT 0,
                file_size INTEGER NOT NULL DEFAULT 0,
                record_type TEXT NOT NULL DEFAULT 'continuous',
                thumbnail_path TEXT DEFAULT '',
                FOREIGN KEY (camera_id) REFERENCES cameras(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_recordings_cam_time ON recordings(camera_id, start_time);

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                camera_id INTEGER,
                channel INTEGER,
                camera_name TEXT DEFAULT '',
                event_type TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'info',
                message TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0,
                snapshot_path TEXT DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_events_time ON events(timestamp DESC);

            CREATE TABLE IF NOT EXISTS schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                camera_id INTEGER NOT NULL,
                day_of_week INTEGER NOT NULL,
                hours_json TEXT NOT NULL,
                UNIQUE(camera_id, day_of_week),
                FOREIGN KEY (camera_id) REFERENCES cameras(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        now = datetime.now().isoformat(timespec="seconds")

        # Default admin user
        cur = conn.execute("SELECT COUNT(*) FROM users")
        if cur.fetchone()[0] == 0:
            conn.execute(
                "INSERT INTO users (username, password_hash, role, full_name, enabled, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                ("admin", hash_password("admin123"), "admin", "System Administrator", now),
            )

        # Default settings
        default_settings = {
            "device_name": "NVR-PRO-16CH",
            "device_model": "DHI-NVR5216-4KS2-PY",
            "firmware_version": "5.0.1-Python",
            "timezone": "Asia/Ho_Chi_Minh",
            "segment_duration_sec": "300",
            "retention_days": "30",
            "auto_overwrite": "true",
            "ntp_server": "pool.ntp.org",
            "language": "vi",
            "live_quality": "hd",
        }
        for k, v in default_settings.items():
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

        # Default storage pool
        cur = conn.execute("SELECT COUNT(*) FROM storage_pools")
        if cur.fetchone()[0] == 0:
            conn.execute(
                """INSERT INTO storage_pools
                (name, path, device, mountpoint, fstype, max_usage_percent, overwrite_policy, is_active, priority, created_at)
                VALUES (?, ?, ?, ?, ?, 90, 'overwrite', 1, 1, ?)""",
                ("Default Storage", str(DEFAULT_STORAGE_DIR), "local", str(DEFAULT_STORAGE_DIR.anchor), "local", now),
            )

        # Initial boot event if events table is empty
        cur = conn.execute("SELECT COUNT(*) FROM events")
        if cur.fetchone()[0] == 0:
            conn.execute(
                """INSERT INTO events (timestamp, camera_id, channel, camera_name, event_type, severity, message, acknowledged)
                VALUES (?, NULL, NULL, 'SYSTEM', 'system_boot', 'info', 'Hệ thống NVR khởi động thành công (Sẵn sàng thêm Camera IP/ONVIF/P2P)', 0)""",
                (now,),
            )


def log_event(
    event_type: str,
    message: str,
    severity: str = "info",
    camera_id: Optional[int] = None,
    channel: Optional[int] = None,
    camera_name: str = "SYSTEM",
    snapshot_path: str = "",
):
    now = datetime.now().isoformat(timespec="seconds")
    with get_db() as conn:
        conn.execute(
            """INSERT INTO events (timestamp, camera_id, channel, camera_name, event_type, severity, message, acknowledged, snapshot_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)""",
            (now, camera_id, channel, camera_name, event_type, severity, message, snapshot_path),
        )


def create_session(user_id: int, hours: int = 24) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now()
    expires = now + timedelta(hours=hours)
    with get_db() as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (token, user_id, expires.isoformat(timespec="seconds"), now.isoformat(timespec="seconds")),
        )
    return token


def get_user_by_token(token: str) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    with get_db() as conn:
        row = conn.execute(
            """SELECT u.id, u.username, u.role, u.full_name, u.enabled, s.expires_at
            FROM sessions s JOIN users u ON s.user_id = u.id
            WHERE s.token = ?""",
            (token,),
        ).fetchone()
        if not row or not row["enabled"]:
            return None
        if datetime.fromisoformat(row["expires_at"]) < datetime.now():
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            return None
        return dict(row)


def delete_session(token: str):
    with get_db() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
