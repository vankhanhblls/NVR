import json
from typing import Any, Dict, List

from .database import get_db

PERMISSION_DEFS: List[Dict[str, str]] = [
    {"key": "live_view", "label": "Xem trực tiếp (Live View)", "group": "Giám sát"},
    {"key": "ptz_control", "label": "Điều khiển PTZ", "group": "Giám sát"},
    {"key": "snapshot", "label": "Chụp ảnh nhanh (Snapshot)", "group": "Giám sát"},
    {"key": "manual_record", "label": "Bật/Tắt ghi thủ công", "group": "Giám sát"},
    {"key": "playback", "label": "Xem lại (Playback)", "group": "Lưu trữ"},
    {"key": "download_recording", "label": "Tải / Xóa bản ghi", "group": "Lưu trữ"},
    {"key": "events_view", "label": "Xem Sự kiện & Cảnh báo", "group": "Cảnh báo"},
    {"key": "events_ack", "label": "Xác nhận cảnh báo", "group": "Cảnh báo"},
    {"key": "camera_manage", "label": "Quản lý Camera & Quét ONVIF", "group": "Cài đặt"},
    {"key": "record_config", "label": "Cấu hình Ghi hình & Lịch", "group": "Cài đặt"},
    {"key": "storage_manage", "label": "Quản lý Ổ cứng & Thư mục", "group": "Cài đặt"},
    {"key": "system_manage", "label": "Hệ thống, P2P & Tài khoản", "group": "Cài đặt"},
]

ALL_PERM_KEYS = [p["key"] for p in PERMISSION_DEFS]

ROLE_DEFAULTS: Dict[str, List[str]] = {
    "admin": list(ALL_PERM_KEYS),
    "operator": [
        "live_view",
        "ptz_control",
        "snapshot",
        "manual_record",
        "playback",
        "download_recording",
        "events_view",
        "events_ack",
    ],
    "viewer": [
        "live_view",
        "playback",
        "events_view",
    ],
}


def ensure_rbac_and_record_schema():
    """Safely migrate DB for RBAC permissions_json and per-camera recording config fields."""
    with get_db() as conn:
        # 1. Users permissions_json
        u_cols = [r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
        if "permissions_json" not in u_cols:
            conn.execute("ALTER TABLE users ADD COLUMN permissions_json TEXT DEFAULT ''")

        # Backfill empty permissions_json based on role
        users = conn.execute("SELECT id, role, permissions_json FROM users").fetchall()
        for u in users:
            if not u["permissions_json"]:
                perms = ROLE_DEFAULTS.get(u["role"], ROLE_DEFAULTS["viewer"])
                conn.execute("UPDATE users SET permissions_json = ? WHERE id = ?", (json.dumps(perms), u["id"]))

        # 2. Camera recording config columns
        c_cols = [r["name"] for r in conn.execute("PRAGMA table_info(cameras)").fetchall()]
        cam_migrations = [
            ("bitrate_kbps", "INTEGER DEFAULT 2048"),
            ("record_audio", "INTEGER DEFAULT 1"),
            ("segment_sec", "INTEGER DEFAULT 300"),
            ("pre_record_sec", "INTEGER DEFAULT 5"),
            ("post_record_sec", "INTEGER DEFAULT 10"),
            ("compress_codec", "TEXT DEFAULT 'h265'"),
            ("compress_crf", "INTEGER DEFAULT 28"),
            ("compress_preset", "TEXT DEFAULT 'veryfast'"),
        ]
        for col_name, col_def in cam_migrations:
            if col_name not in c_cols:
                conn.execute(f"ALTER TABLE cameras ADD COLUMN {col_name} {col_def}")


def get_user_permissions(user_id: int, role: str) -> List[str]:
    if role == "admin":
        return list(ALL_PERM_KEYS)
    with get_db() as conn:
        row = conn.execute("SELECT permissions_json FROM users WHERE id = ?", (user_id,)).fetchone()
    if row and row["permissions_json"]:
        try:
            perms = json.loads(row["permissions_json"])
            if isinstance(perms, list):
                return [p for p in perms if p in ALL_PERM_KEYS]
        except Exception:
            pass
    return list(ROLE_DEFAULTS.get(role, ROLE_DEFAULTS["viewer"]))
