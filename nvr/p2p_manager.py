import secrets
import time
from typing import Any, Dict, List, Set

from fastapi import WebSocket

from .database import get_db, log_event


def ensure_p2p_schema():
    """Safely migrate DB to include p2p_uid column and default P2P settings."""
    with get_db() as conn:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(cameras)").fetchall()]
        if "p2p_uid" not in cols:
            conn.execute("ALTER TABLE cameras ADD COLUMN p2p_uid TEXT DEFAULT ''")

        sn_default = f"NVR-PY-{secrets.token_hex(4).upper()}"
        defaults = {
            "p2p_enabled": "true",
            "p2p_sn": sn_default,
            "p2p_access_code": secrets.token_hex(3).upper(),
            "p2p_stun_server": "stun:stun.l.google.com:19302",
            "p2p_turn_server": "",
        }
        for k, v in defaults.items():
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))


def get_p2p_config() -> Dict[str, Any]:
    with get_db() as conn:
        rows = conn.execute("SELECT key, value FROM settings WHERE key LIKE 'p2p_%'").fetchall()
    cfg = {r["key"]: r["value"] for r in rows}
    return {
        "enabled": cfg.get("p2p_enabled", "true") == "true",
        "sn": cfg.get("p2p_sn", "NVR-PY-00000000"),
        "access_code": cfg.get("p2p_access_code", "123456"),
        "stun_server": cfg.get("p2p_stun_server", "stun:stun.l.google.com:19302"),
        "turn_server": cfg.get("p2p_turn_server", ""),
        "status": "Online (NAT Ready)" if cfg.get("p2p_enabled", "true") == "true" else "Offline",
        "active_peers": p2p_hub.peer_count(),
    }


def update_p2p_config(data: Dict[str, Any]) -> Dict[str, Any]:
    mapping = {
        "enabled": ("p2p_enabled", lambda v: "true" if v else "false"),
        "access_code": ("p2p_access_code", str),
        "stun_server": ("p2p_stun_server", str),
        "turn_server": ("p2p_turn_server", str),
    }
    with get_db() as conn:
        for field, (db_key, conv) in mapping.items():
            if field in data:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (db_key, conv(data[field])),
                )
    log_event("p2p", "Đã cập nhật cấu hình truyền dẫn P2P (WebRTC/STUN)", severity="info")
    return get_p2p_config()


class P2PSignalingHub:
    """WebSocket signaling server for WebRTC P2P (SDP offer/answer & ICE candidates)."""

    def __init__(self):
        self.rooms: Dict[str, Set[WebSocket]] = {}
        self.peer_meta: Dict[WebSocket, Dict[str, Any]] = {}

    async def connect(self, room_id: str, ws: WebSocket, role: str = "viewer"):
        await ws.accept()
        self.rooms.setdefault(room_id, set()).add(ws)
        self.peer_meta[ws] = {"room": room_id, "role": role, "connected_at": time.time()}

    def disconnect(self, room_id: str, ws: WebSocket):
        if room_id in self.rooms:
            self.rooms[room_id].discard(ws)
            if not self.rooms[room_id]:
                del self.rooms[room_id]
        self.peer_meta.pop(ws, None)

    async def broadcast(self, room_id: str, sender: WebSocket, message: Dict[str, Any]):
        for peer in list(self.rooms.get(room_id, [])):
            if peer is not sender:
                try:
                    await peer.send_json(message)
                except Exception:
                    self.disconnect(room_id, peer)

    def peer_count(self) -> int:
        return len(self.peer_meta)


p2p_hub = P2PSignalingHub()
