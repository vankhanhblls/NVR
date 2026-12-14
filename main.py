import json
import os
import platform
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from nvr.ai_detector import ensure_ai_schema
from nvr.database import (
    SNAPSHOT_DIR,
    create_session,
    delete_session,
    get_db,
    get_user_by_token,
    hash_password,
    init_db,
    log_event,
    verify_password,
)
from nvr.ffmpeg_finder import detect_ffmpeg, detect_video_codec, save_ffmpeg_path
from nvr.p2p_manager import ensure_p2p_schema, get_p2p_config, p2p_hub, update_p2p_config
from nvr.rbac import ALL_PERM_KEYS, PERMISSION_DEFS, ROLE_DEFAULTS, ensure_rbac_and_record_schema, get_user_permissions
from nvr.security import encrypt_secret, login_limiter
from nvr.storage_manager import (
    browse_directory,
    create_storage_directory,
    get_storage_pools,
    list_system_disks,
)
from nvr.stream_manager import discover_onvif_cameras, probe_camera_stream, stream_manager

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
BOOT_TIME = time.time()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    ensure_p2p_schema()
    ensure_rbac_and_record_schema()
    ensure_ai_schema()
    stream_manager.start()
    yield
    stream_manager.stop()


app = FastAPI(title="NVR Pro WebApp (Dahua Style)", version="5.0.1", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=()"
    response.headers["Content-Security-Policy"] = "default-src 'self' 'unsafe-inline' data: blob: ws: wss:; img-src 'self' data: blob:; media-src 'self' blob:;"
    return response

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/snapshots", StaticFiles(directory=str(SNAPSHOT_DIR)), name="snapshots")


# ---------- Auth Dependency ----------
def get_current_user(
    authorization: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    tok = token
    if not tok and authorization and authorization.startswith("Bearer "):
        tok = authorization.split(" ", 1)[1].strip()
    user = get_user_by_token(tok or "")
    if not user:
        raise HTTPException(status_code=401, detail="Chưa đăng nhập hoặc phiên đã hết hạn")
    user["permissions"] = get_user_permissions(user["id"], user["role"])
    return user


def require_perm(perm_key: str):
    def _checker(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if user["role"] == "admin" or perm_key in user.get("permissions", []):
            return user
        raise HTTPException(
            status_code=403,
            detail=f"Tài khoản '{user['username']}' không có quyền thực hiện thao tác này ({perm_key})",
        )
    return _checker


# ---------- Pydantic Models ----------
class LoginReq(BaseModel):
    username: str
    password: str


class CameraIn(BaseModel):
    channel: int
    name: str
    protocol: str = "RTSP"
    ip: str = ""
    port: int = 554
    username: str = "admin"
    password: str = ""
    rtsp_url: str = ""
    sub_rtsp_url: str = ""
    p2p_uid: str = ""
    enabled: int = 1
    record_mode: str = "continuous"
    motion_sensitivity: int = 60
    ptz_enabled: int = 0
    resolution: str = "1920x1080"
    fps: int = 25


class PtzReq(BaseModel):
    action: str
    speed: int = 5
    preset: Optional[int] = None


class ProbeCamReq(BaseModel):
    ip: str
    port: int = 554
    username: str = "admin"
    password: str = ""
    xaddr: str = ""
    protocol: str = "ONVIF"


class MkdirReq(BaseModel):
    base_path: str
    folder_name: str
    add_as_pool: bool = True
    pool_name: Optional[str] = None
    device: str = ""
    mountpoint: str = ""
    fstype: str = ""
    max_usage_percent: int = 90
    overwrite_policy: str = "overwrite"


class StoragePoolIn(BaseModel):
    name: str
    path: str
    device: str = ""
    mountpoint: str = ""
    fstype: str = ""
    max_usage_percent: int = 90
    overwrite_policy: str = "overwrite"
    is_active: int = 1
    priority: int = 1


class ScheduleIn(BaseModel):
    days: Dict[str, List[str]]  # {"0": ["continuous", ... 24 items], ..., "6": [...]}


class UserIn(BaseModel):
    username: str
    password: str
    role: str = "operator"
    full_name: str = ""
    permissions: Optional[List[str]] = None


class UserPermsIn(BaseModel):
    role: str = "operator"
    permissions: List[str] = []


class RecordConfigIn(BaseModel):
    record_mode: str = "continuous"
    resolution: str = "1920x1080"
    fps: int = 25
    bitrate_kbps: int = 2048
    record_audio: int = 1
    segment_sec: int = 300
    pre_record_sec: int = 5
    post_record_sec: int = 10
    motion_sensitivity: int = 60
    compress_codec: str = "h265"
    compress_crf: int = 28
    compress_preset: str = "veryfast"


class AiConfigIn(BaseModel):
    ai_enabled: int = 1
    ai_detect_person: int = 1
    ai_detect_vehicle: int = 1
    ai_detect_animal: int = 0
    ai_min_confidence: int = 60
    ai_cooldown_sec: int = 15
    motion_sensitivity: int = 60
    ai_zone_json: str = '{"x1":10,"y1":15,"x2":90,"y2":90}'
    ai_anti_wind: int = 1
    ai_min_area_pct: float = 2.5
    ai_min_frames: int = 3
    ai_schedule_json: Optional[str] = None
    motion_preview_retention_days: Optional[int] = None


# ---------- Frontend Entry ----------
@app.get("/", response_class=HTMLResponse)
def serve_index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>NVR WebApp</h1><p>Frontend chưa được khởi tạo.</p>")
    return HTMLResponse(index_file.read_text(encoding="utf-8"))


# ---------- Auth Routes ----------
@app.post("/api/auth/login")
def login(req: LoginReq, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    allowed, wait_sec = login_limiter.check_allowed(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Quá nhiều lần đăng nhập sai. Vui lòng thử lại sau {wait_sec} giây.",
        )

    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE username = ?", (req.username,)).fetchone()
    if not user or not user["enabled"] or not verify_password(req.password, user["password_hash"]):
        login_limiter.record_failure(client_ip, req.username)
        raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu")

    login_limiter.record_success(client_ip)
    token = create_session(user["id"])
    log_event("auth", f"Người dùng '{user['username']}' đăng nhập từ {client_ip}", severity="info")
    return {
        "token": token,
        "user": {
            "id": user["id"],
            "username": user["username"],
            "role": user["role"],
            "full_name": user["full_name"],
            "permissions": get_user_permissions(user["id"], user["role"]),
        },
    }


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    if authorization and authorization.startswith("Bearer "):
        delete_session(authorization.split(" ", 1)[1].strip())
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: Dict[str, Any] = Depends(get_current_user)):
    return {"user": user}


# ---------- Camera Routes ----------
@app.get("/api/cameras")
def list_cameras(user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM cameras ORDER BY channel ASC").fetchall()
    cams = []
    for r in rows:
        item = dict(r)
        item["has_password"] = bool(item.get("password"))
        item["password"] = ""  # Never leak encrypted/raw camera password to frontend
        if item.get("enabled"):
            health = stream_manager.get_camera_health(item["id"])
            item["status"] = health["status"]
            item["last_frame_age_sec"] = health["last_frame_age_sec"]
            item["reconnect_count"] = health["reconnect_count"]
        else:
            item["status"] = "offline"
            item["last_frame_age_sec"] = None
            item["reconnect_count"] = 0
        cams.append(item)
    return {"cameras": cams}


@app.post("/api/cameras")
def create_camera(cam: CameraIn, user: Dict[str, Any] = Depends(require_perm("camera_manage"))):
    now = datetime.now().isoformat(timespec="seconds")
    try:
        with get_db() as conn:
            cur = conn.execute(
                """INSERT INTO cameras
                (channel, name, protocol, ip, port, username, password, rtsp_url, sub_rtsp_url, p2p_uid,
                 enabled, record_mode, motion_sensitivity, ptz_enabled, resolution, fps, status, is_recording, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'online', ?, ?)""",
                (
                    cam.channel,
                    cam.name,
                    cam.protocol.upper(),
                    cam.ip,
                    cam.port,
                    cam.username,
                    encrypt_secret(cam.password),
                    cam.rtsp_url or (f"p2p://{cam.p2p_uid}" if cam.p2p_uid else ""),
                    cam.sub_rtsp_url,
                    cam.p2p_uid,
                    cam.enabled,
                    cam.record_mode,
                    cam.motion_sensitivity,
                    cam.ptz_enabled,
                    cam.resolution,
                    cam.fps,
                    1 if (cam.enabled and cam.record_mode != "off") else 0,
                    now,
                ),
            )
            cam_id = cur.lastrowid
            default_hours = json.dumps([cam.record_mode] * 24)
            for dow in range(7):
                conn.execute(
                    "INSERT OR IGNORE INTO schedules (camera_id, day_of_week, hours_json) VALUES (?, ?, ?)",
                    (cam_id, dow, default_hours),
                )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Không thể thêm camera (trùng kênh?): {e}")

    log_event("camera", f"Đã thêm camera {cam.name} (CH{cam.channel:02d})", camera_id=cam_id, channel=cam.channel, camera_name=cam.name)
    stream_manager.sync_live_hubs()
    stream_manager.sync_recorders()
    return {"id": cam_id, "ok": True}


@app.put("/api/cameras/{camera_id}")
def update_camera(camera_id: int, cam: CameraIn, user: Dict[str, Any] = Depends(require_perm("camera_manage"))):
    try:
        with get_db() as conn:
            existing = conn.execute("SELECT password FROM cameras WHERE id = ?", (camera_id,)).fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Camera không tồn tại")
            enc_pass = encrypt_secret(cam.password) if cam.password else existing["password"]
            conn.execute(
                """UPDATE cameras SET
                channel=?, name=?, protocol=?, ip=?, port=?, username=?, password=?, rtsp_url=?, sub_rtsp_url=?, p2p_uid=?,
                enabled=?, record_mode=?, motion_sensitivity=?, ptz_enabled=?, resolution=?, fps=?, is_recording=?
                WHERE id=?""",
                (
                    cam.channel,
                    cam.name,
                    cam.protocol.upper(),
                    cam.ip,
                    cam.port,
                    cam.username,
                    enc_pass,
                    cam.rtsp_url or (f"p2p://{cam.p2p_uid}" if cam.p2p_uid else ""),
                    cam.sub_rtsp_url,
                    cam.p2p_uid,
                    cam.enabled,
                    cam.record_mode,
                    cam.motion_sensitivity,
                    cam.ptz_enabled,
                    cam.resolution,
                    cam.fps,
                    1 if (cam.enabled and cam.record_mode != "off") else 0,
                    camera_id,
                ),
            )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Không thể cập nhật camera (trùng kênh?): {e}")
    log_event("camera", f"Đã cập nhật cấu hình camera {cam.name}", camera_id=camera_id, channel=cam.channel, camera_name=cam.name)
    stream_manager.restart_live_hub(camera_id)
    stream_manager.restart_recorder(camera_id)
    return {"ok": True}


@app.delete("/api/cameras/{camera_id}")
def delete_camera(camera_id: int, user: Dict[str, Any] = Depends(require_perm("camera_manage"))):
    with get_db() as conn:
        row = conn.execute("SELECT name, channel FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Camera không tồn tại")
        conn.execute("DELETE FROM cameras WHERE id = ?", (camera_id,))
    log_event("camera", f"Đã xóa camera {row['name']} (CH{row['channel']:02d})", severity="warning")
    stream_manager.sync_live_hubs()
    stream_manager.sync_recorders()
    return {"ok": True}


@app.post("/api/cameras/discover")
def discover_cameras(user: Dict[str, Any] = Depends(require_perm("camera_manage"))):
    devices = discover_onvif_cameras(timeout=2.0)
    return {"devices": devices, "count": len(devices)}


@app.post("/api/cameras/probe")
def probe_camera(req: ProbeCamReq, user: Dict[str, Any] = Depends(require_perm("camera_manage"))):
    return probe_camera_stream(
        ip=req.ip,
        port=req.port,
        username=req.username,
        password=req.password,
        xaddr=req.xaddr,
        protocol=req.protocol,
    )


@app.get("/api/stream/{camera_id}")
def live_stream(camera_id: int, token: Optional[str] = Query(default=None)):
    u = get_user_by_token(token or "")
    if not u:
        raise HTTPException(status_code=401, detail="Unauthorized")
    perms = get_user_permissions(u["id"], u["role"])
    if u["role"] != "admin" and "live_view" not in perms:
        raise HTTPException(status_code=403, detail="Không có quyền xem trực tiếp")
    return StreamingResponse(
        stream_manager.mjpeg_generator(camera_id),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/api/stream/{camera_id}/h264")
def live_stream_h264(camera_id: int, token: Optional[str] = Query(default=None)):
    """Server-side H.265 -> H.264 live stream for browser <video> tag."""
    u = get_user_by_token(token or "")
    if not u:
        raise HTTPException(status_code=401, detail="Unauthorized")
    perms = get_user_permissions(u["id"], u["role"])
    if u["role"] != "admin" and "live_view" not in perms:
        raise HTTPException(status_code=403, detail="Không có quyền xem trực tiếp")
    return StreamingResponse(
        stream_manager.h264_live_generator(camera_id),
        media_type="video/mp4",
    )


@app.post("/api/cameras/{camera_id}/ptz")
def control_ptz(camera_id: int, req: PtzReq, user: Dict[str, Any] = Depends(require_perm("ptz_control"))):
    try:
        return stream_manager.ptz_command(camera_id, req.action, req.speed, req.preset)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/cameras/{camera_id}/snapshot")
def take_snapshot(camera_id: int, user: Dict[str, Any] = Depends(require_perm("snapshot"))):
    try:
        return stream_manager.capture_snapshot(camera_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/cameras/{camera_id}/record-config")
def update_record_config(camera_id: int, cfg: RecordConfigIn, user: Dict[str, Any] = Depends(require_perm("record_config"))):
    with get_db() as conn:
        row = conn.execute("SELECT name, channel, enabled FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Camera không tồn tại")
        is_rec = 1 if (row["enabled"] and cfg.record_mode != "off") else 0
        conn.execute(
            """UPDATE cameras SET
            record_mode=?, resolution=?, fps=?, bitrate_kbps=?, record_audio=?,
            segment_sec=?, pre_record_sec=?, post_record_sec=?, motion_sensitivity=?,
            compress_codec=?, compress_crf=?, compress_preset=?, is_recording=?
            WHERE id=?""",
            (
                cfg.record_mode,
                cfg.resolution,
                cfg.fps,
                cfg.bitrate_kbps,
                cfg.record_audio,
                cfg.segment_sec,
                cfg.pre_record_sec,
                cfg.post_record_sec,
                cfg.motion_sensitivity,
                cfg.compress_codec,
                cfg.compress_crf,
                cfg.compress_preset,
                is_rec,
                camera_id,
            ),
        )
    log_event(
        "record_config",
        f"Cập nhật cấu hình & nén ghi hình {row['name']}: mode={cfg.record_mode}, codec={cfg.compress_codec.upper()} (CRF={cfg.compress_crf}, {cfg.compress_preset})",
        camera_id=camera_id,
        channel=row["channel"],
        camera_name=row["name"],
    )
    stream_manager.restart_recorder(camera_id)
    return {"ok": True}


@app.put("/api/cameras/{camera_id}/ai-config")
def update_ai_config(camera_id: int, cfg: AiConfigIn, user: Dict[str, Any] = Depends(require_perm("record_config"))):
    with get_db() as conn:
        row = conn.execute("SELECT name, channel FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Camera không tồn tại")
        conn.execute(
            """UPDATE cameras SET
            ai_enabled=?, ai_detect_person=?, ai_detect_vehicle=?, ai_detect_animal=?,
            ai_min_confidence=?, ai_cooldown_sec=?, motion_sensitivity=?, ai_zone_json=?,
            ai_anti_wind=?, ai_min_area_pct=?, ai_min_frames=?, ai_schedule_json=COALESCE(?, ai_schedule_json)
            WHERE id=?""",
            (
                cfg.ai_enabled,
                cfg.ai_detect_person,
                cfg.ai_detect_vehicle,
                cfg.ai_detect_animal,
                cfg.ai_min_confidence,
                cfg.ai_cooldown_sec,
                cfg.motion_sensitivity,
                cfg.ai_zone_json,
                cfg.ai_anti_wind,
                cfg.ai_min_area_pct,
                cfg.ai_min_frames,
                cfg.ai_schedule_json,
                camera_id,
            ),
        )
        if cfg.motion_preview_retention_days is not None:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('motion_preview_retention_days', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(max(1, cfg.motion_preview_retention_days)),),
            )
    log_event(
        "ai_config",
        f"Cập nhật AI SMD Plus trên {row['name']}: Người={bool(cfg.ai_detect_person)}, Xe={bool(cfg.ai_detect_vehicle)}, Khác={bool(cfg.ai_detect_animal)}",
        camera_id=camera_id,
        channel=row["channel"],
        camera_name=row["name"],
    )
    return {"ok": True}


@app.post("/api/cameras/{camera_id}/reboot")
def api_reboot_camera(camera_id: int, user: Dict[str, Any] = Depends(require_perm("camera_manage"))):
    try:
        return stream_manager.reboot_camera(camera_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/cameras/{camera_id}/manual-record")
def toggle_manual_record(camera_id: int, user: Dict[str, Any] = Depends(require_perm("manual_record"))):
    with get_db() as conn:
        row = conn.execute("SELECT name, channel, is_recording, record_mode FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Camera không tồn tại")
        new_rec = 0 if row["is_recording"] else 1
        new_mode = "manual" if new_rec else "off"
        conn.execute("UPDATE cameras SET is_recording=?, record_mode=? WHERE id=?", (new_rec, new_mode, camera_id))
    log_event(
        "record",
        f"{'Bắt đầu' if new_rec else 'Dừng'} ghi hình thủ công trên {row['name']}",
        severity="info",
        camera_id=camera_id,
        channel=row["channel"],
        camera_name=row["name"],
    )
    stream_manager.restart_recorder(camera_id)
    return {"ok": True, "is_recording": new_rec, "record_mode": new_mode}


# ---------- Recordings & Playback Routes ----------
@app.get("/api/recordings/calendar")
def recordings_calendar(
    camera_id: Optional[int] = Query(default=None),
    month: str = Query(..., description="YYYY-MM"),
    user: Dict[str, Any] = Depends(require_perm("playback")),
):
    """Return days in YYYY-MM that have video recordings (green) and motion/AI events (red)."""
    prefix = f"{month}%"
    with get_db() as conn:
        if camera_id is not None:
            rec_rows = conn.execute(
                "SELECT DISTINCT substr(start_time, 1, 10) AS d, record_type FROM recordings WHERE camera_id = ? AND start_time LIKE ?",
                (camera_id, prefix),
            ).fetchall()
            ev_rows = conn.execute(
                "SELECT DISTINCT substr(timestamp, 1, 10) AS d FROM events WHERE camera_id = ? AND timestamp LIKE ? AND event_type IN ('ai_person','ai_vehicle','ai_animal','motion')",
                (camera_id, prefix),
            ).fetchall()
        else:
            rec_rows = conn.execute(
                "SELECT DISTINCT substr(start_time, 1, 10) AS d, record_type FROM recordings WHERE start_time LIKE ?",
                (prefix,),
            ).fetchall()
            ev_rows = conn.execute(
                "SELECT DISTINCT substr(timestamp, 1, 10) AS d FROM events WHERE timestamp LIKE ? AND event_type IN ('ai_person','ai_vehicle','ai_animal','motion')",
                (prefix,),
            ).fetchall()

    video_days = sorted({r["d"] for r in rec_rows if r["d"]})
    motion_days = sorted(
        {r["d"] for r in rec_rows if r["d"] and r["record_type"] in ("motion", "alarm")}
        | {r["d"] for r in ev_rows if r["d"]}
    )
    return {"month": month, "video_days": video_days, "motion_days": motion_days}


@app.get("/api/recordings")
def list_recordings(
    camera_id: Optional[int] = Query(default=None),
    date: Optional[str] = Query(default=None),  # YYYY-MM-DD
    record_type: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(require_perm("playback")),
):
    query = "SELECT r.*, c.name as camera_name FROM recordings r JOIN cameras c ON r.camera_id = c.id WHERE 1=1"
    params: List[Any] = []
    if camera_id is not None:
        query += " AND r.camera_id = ?"
        params.append(camera_id)
    if date:
        query += " AND r.start_time LIKE ?"
        params.append(f"{date}%")
    if record_type and record_type != "all":
        query += " AND r.record_type = ?"
        params.append(record_type)
    query += " ORDER BY r.start_time ASC"

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()
    return {"recordings": [dict(r) for r in rows]}


@app.get("/api/recordings/{rec_id}/media")
def get_recording_media(
    rec_id: int,
    token: Optional[str] = Query(default=None),
    download: int = Query(default=0),
):
    u = get_user_by_token(token or "")
    if not u:
        raise HTTPException(status_code=401, detail="Unauthorized")
    perms = get_user_permissions(u["id"], u["role"])
    req_perm = "download_recording" if download else "playback"
    if u["role"] != "admin" and req_perm not in perms:
        raise HTTPException(status_code=403, detail=f"Không có quyền {req_perm}")
    with get_db() as conn:
        rec = conn.execute("SELECT * FROM recordings WHERE id = ?", (rec_id,)).fetchone()
    if not rec or not os.path.exists(rec["file_path"]):
        raise HTTPException(status_code=404, detail="Tệp ghi hình không tồn tại")
    ext = Path(rec["file_path"]).suffix.lower()
    if ext == ".mp4" and not download:
        codec = detect_video_codec(rec["file_path"])
        if codec == "hevc":
            # Auto-transcode H.265 -> H.264 on server for browser playback
            return StreamingResponse(
                stream_manager.transcode_file_to_h264(rec["file_path"]),
                media_type="video/mp4",
            )
    media_type = "video/mp4" if ext == ".mp4" else "image/jpeg"
    return FileResponse(rec["file_path"], media_type=media_type, filename=os.path.basename(rec["file_path"]))


@app.delete("/api/recordings/{rec_id}")
def delete_recording(rec_id: int, user: Dict[str, Any] = Depends(require_perm("download_recording"))):
    with get_db() as conn:
        rec = conn.execute("SELECT * FROM recordings WHERE id = ?", (rec_id,)).fetchone()
        if not rec:
            raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi")
        if os.path.exists(rec["file_path"]):
            try:
                os.remove(rec["file_path"])
            except Exception:
                pass
        conn.execute("DELETE FROM recordings WHERE id = ?", (rec_id,))
    return {"ok": True}


# ---------- Schedules Routes ----------
@app.get("/api/schedules/{camera_id}")
def get_schedule(camera_id: int, user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        rows = conn.execute("SELECT day_of_week, hours_json FROM schedules WHERE camera_id = ? ORDER BY day_of_week", (camera_id,)).fetchall()
    days = {str(r["day_of_week"]): json.loads(r["hours_json"]) for r in rows}
    if not days:
        days = {str(d): ["continuous"] * 24 for d in range(7)}
    return {"camera_id": camera_id, "days": days}


@app.put("/api/schedules/{camera_id}")
def save_schedule(camera_id: int, body: ScheduleIn, user: Dict[str, Any] = Depends(require_perm("record_config"))):
    with get_db() as conn:
        for d_str, hours in body.days.items():
            dow = int(d_str)
            conn.execute(
                """INSERT INTO schedules (camera_id, day_of_week, hours_json)
                VALUES (?, ?, ?)
                ON CONFLICT(camera_id, day_of_week) DO UPDATE SET hours_json=excluded.hours_json""",
                (camera_id, dow, json.dumps(hours[:24])),
            )
    log_event("schedule", f"Đã lưu lịch ghi hình cho Camera ID {camera_id}", camera_id=camera_id)
    return {"ok": True}


# ---------- Storage & Linux Hard Drive Routes ----------
@app.get("/api/storage/disks")
def api_list_disks(user: Dict[str, Any] = Depends(require_perm("storage_manage"))):
    return list_system_disks()


@app.get("/api/storage/browse")
def api_browse_dir(path: Optional[str] = Query(default=None), user: Dict[str, Any] = Depends(require_perm("storage_manage"))):
    try:
        return browse_directory(path)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/storage/mkdir")
def api_create_storage_dir(req: MkdirReq, user: Dict[str, Any] = Depends(require_perm("storage_manage"))):
    try:
        info = create_storage_directory(req.base_path, req.folder_name)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    pool_id = None
    if req.add_as_pool:
        now = datetime.now().isoformat(timespec="seconds")
        pname = req.pool_name or f"NVR Pool ({req.folder_name})"
        with get_db() as conn:
            cur = conn.execute(
                """INSERT OR REPLACE INTO storage_pools
                (name, path, device, mountpoint, fstype, max_usage_percent, overwrite_policy, is_active, priority, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1, ?)""",
                (pname, info["path"], req.device, req.mountpoint or req.base_path, req.fstype, req.max_usage_percent, req.overwrite_policy, now),
            )
            pool_id = cur.lastrowid
    return {"ok": True, "directory": info, "pool_id": pool_id}


@app.get("/api/storage/pools")
def api_list_pools(user: Dict[str, Any] = Depends(get_current_user)):
    return {"pools": get_storage_pools()}


@app.post("/api/storage/pools")
def api_add_pool(pool: StoragePoolIn, user: Dict[str, Any] = Depends(require_perm("storage_manage"))):
    p = Path(pool.path)
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Không thể tạo/truy cập thư mục: {e}")

    now = datetime.now().isoformat(timespec="seconds")
    try:
        with get_db() as conn:
            cur = conn.execute(
                """INSERT INTO storage_pools
                (name, path, device, mountpoint, fstype, max_usage_percent, overwrite_policy, is_active, priority, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    pool.name,
                    str(p),
                    pool.device,
                    pool.mountpoint,
                    pool.fstype,
                    pool.max_usage_percent,
                    pool.overwrite_policy,
                    pool.is_active,
                    pool.priority,
                    now,
                ),
            )
            return {"ok": True, "id": cur.lastrowid}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Đường dẫn lưu trữ đã tồn tại: {e}")


@app.put("/api/storage/pools/{pool_id}")
def api_update_pool(pool_id: int, pool: StoragePoolIn, user: Dict[str, Any] = Depends(require_perm("storage_manage"))):
    with get_db() as conn:
        conn.execute(
            """UPDATE storage_pools SET
            name=?, max_usage_percent=?, overwrite_policy=?, is_active=?, priority=?
            WHERE id=?""",
            (pool.name, pool.max_usage_percent, pool.overwrite_policy, pool.is_active, pool.priority, pool_id),
        )
    return {"ok": True}


@app.delete("/api/storage/pools/{pool_id}")
def api_delete_pool(pool_id: int, user: Dict[str, Any] = Depends(require_perm("storage_manage"))):
    with get_db() as conn:
        conn.execute("DELETE FROM storage_pools WHERE id = ?", (pool_id,))
    return {"ok": True}


# ---------- Events Routes ----------
@app.get("/api/motion-previews")
def list_motion_previews(
    camera_id: Optional[int] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    limit: int = Query(default=60, le=200),
    user: Dict[str, Any] = Depends(require_perm("events_view")),
):
    q = "SELECT * FROM events WHERE event_type IN ('ai_person','ai_vehicle','ai_animal','motion')"
    params: List[Any] = []
    if camera_id is not None:
        q += " AND camera_id = ?"
        params.append(camera_id)
    if event_type and event_type != "all":
        q += " AND event_type = ?"
        params.append(event_type)
    q += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with get_db() as conn:
        rows = conn.execute(q, params).fetchall()
        ret_row = conn.execute("SELECT value FROM settings WHERE key = 'motion_preview_retention_days'").fetchone()
    return {
        "previews": [dict(r) for r in rows],
        "retention_days": int(ret_row["value"]) if ret_row and ret_row["value"] else 7,
    }


@app.get("/api/events")
def list_events(
    event_type: Optional[str] = Query(default=None),
    limit: int = Query(default=100, le=500),
    user: Dict[str, Any] = Depends(require_perm("events_view")),
):
    q = "SELECT * FROM events WHERE 1=1"
    params: List[Any] = []
    if event_type and event_type != "all":
        q += " AND event_type = ?"
        params.append(event_type)
    q += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with get_db() as conn:
        rows = conn.execute(q, params).fetchall()
    return {"events": [dict(r) for r in rows]}


@app.post("/api/events/{event_id}/ack")
def ack_event(event_id: int, user: Dict[str, Any] = Depends(require_perm("events_ack"))):
    with get_db() as conn:
        conn.execute("UPDATE events SET acknowledged = 1 WHERE id = ?", (event_id,))
    return {"ok": True}


@app.post("/api/events/ack-all")
def ack_all_events(user: Dict[str, Any] = Depends(require_perm("events_ack"))):
    with get_db() as conn:
        conn.execute("UPDATE events SET acknowledged = 1")
    return {"ok": True}


# ---------- System & Users Routes ----------
@app.get("/api/system/info")
def system_info(user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        settings = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings").fetchall()}
        cam_count = conn.execute("SELECT COUNT(*) FROM cameras").fetchone()[0]
        rec_count = conn.execute("SELECT COUNT(*) FROM recordings").fetchone()[0]
        unread_events = conn.execute("SELECT COUNT(*) FROM events WHERE acknowledged = 0").fetchone()[0]

    vm = psutil.virtual_memory()
    net_ifaces = []
    for name, addrs in psutil.net_if_addrs().items():
        for a in addrs:
            if a.family.name == "AF_INET" and not a.address.startswith("127."):
                net_ifaces.append({"interface": name, "ip": a.address, "netmask": a.netmask})

    ff_info = detect_ffmpeg()
    return {
        "os": f"{platform.system()} {platform.release()}",
        "hostname": platform.node(),
        "python_version": platform.python_version(),
        "ffmpeg_available": ff_info["available"],
        "ffmpeg_path": ff_info["path"],
        "ffmpeg_version": ff_info["version"],
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "ram_percent": vm.percent,
        "ram_used_gb": round(vm.used / (1024**3), 2),
        "ram_total_gb": round(vm.total / (1024**3), 2),
        "uptime_sec": int(time.time() - BOOT_TIME),
        "camera_count": cam_count,
        "recording_count": rec_count,
        "unread_events": unread_events,
        "network_interfaces": net_ifaces,
        "settings": settings,
    }


@app.post("/api/system/ffmpeg/detect")
def api_detect_ffmpeg(data: Dict[str, str] = {}, user: Dict[str, Any] = Depends(require_perm("system_manage"))):
    custom_path = (data.get("path") or "").strip()
    try:
        info = save_ffmpeg_path(custom_path) if custom_path else detect_ffmpeg(force=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if info["available"]:
        stream_manager.sync_recorders()
    return info


@app.put("/api/system/settings")
def update_settings(data: Dict[str, str], user: Dict[str, Any] = Depends(require_perm("system_manage"))):
    with get_db() as conn:
        for k, v in data.items():
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, str(v)),
            )
    if "live_quality" in data:
        stream_manager.restart_all_live_hubs()
    log_event("system", "Đã cập nhật cài đặt hệ thống NVR", severity="info")
    return {"ok": True}


@app.get("/api/users")
def list_users(user: Dict[str, Any] = Depends(require_perm("system_manage"))):
    with get_db() as conn:
        rows = conn.execute("SELECT id, username, role, full_name, enabled, created_at, permissions_json FROM users ORDER BY id").fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["permissions"] = get_user_permissions(item["id"], item["role"])
        out.append(item)
    return {"users": out}


@app.get("/api/rbac/matrix")
def get_rbac_matrix(user: Dict[str, Any] = Depends(require_perm("system_manage"))):
    with get_db() as conn:
        rows = conn.execute("SELECT id, username, role, full_name, enabled, created_at FROM users ORDER BY id").fetchall()
    users_out = []
    for r in rows:
        u = dict(r)
        u["permissions"] = get_user_permissions(u["id"], u["role"])
        users_out.append(u)
    return {
        "permission_defs": PERMISSION_DEFS,
        "role_defaults": ROLE_DEFAULTS,
        "users": users_out,
    }


@app.put("/api/users/{user_id}/permissions")
def update_user_permissions(user_id: int, body: UserPermsIn, user: Dict[str, Any] = Depends(require_perm("system_manage"))):
    clean_perms = list(ALL_PERM_KEYS) if body.role == "admin" else [p for p in body.permissions if p in ALL_PERM_KEYS]
    with get_db() as conn:
        row = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Tài khoản không tồn tại")
        conn.execute(
            "UPDATE users SET role = ?, permissions_json = ? WHERE id = ?",
            (body.role, json.dumps(clean_perms), user_id),
        )
    log_event("rbac", f"Đã cập nhật ma trận phân quyền cho tài khoản '{row['username']}' ({body.role})", severity="info")
    return {"ok": True, "permissions": clean_perms}


@app.post("/api/users")
def create_user(u: UserIn, user: Dict[str, Any] = Depends(require_perm("system_manage"))):
    if len(u.username.strip()) < 3 or len(u.password) < 6:
        raise HTTPException(status_code=400, detail="Tên đăng nhập tối thiểu 3 ký tự và mật khẩu tối thiểu 6 ký tự")
    now = datetime.now().isoformat(timespec="seconds")
    perms = list(ALL_PERM_KEYS) if u.role == "admin" else (
        [p for p in (u.permissions or ROLE_DEFAULTS.get(u.role, ROLE_DEFAULTS["viewer"])) if p in ALL_PERM_KEYS]
    )
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, role, full_name, enabled, created_at, permissions_json) VALUES (?, ?, ?, ?, 1, ?, ?)",
                (u.username, hash_password(u.password), u.role, u.full_name, now, json.dumps(perms)),
            )
    except Exception:
        raise HTTPException(status_code=400, detail="Tên đăng nhập đã tồn tại")
    log_event("rbac", f"Đã tạo tài khoản '{u.username}' với quyền {u.role}", severity="info")
    return {"ok": True}


@app.delete("/api/users/{user_id}")
def delete_user(user_id: int, user: Dict[str, Any] = Depends(require_perm("system_manage"))):
    if user["id"] == user_id:
        raise HTTPException(status_code=400, detail="Không thể tự xóa tài khoản đang đăng nhập")
    with get_db() as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    return {"ok": True}


# ---------- P2P (WebRTC Signaling & Cloud SN) Routes ----------
@app.get("/api/p2p/status")
def api_p2p_status(user: Dict[str, Any] = Depends(get_current_user)):
    return get_p2p_config()


@app.put("/api/p2p/config")
def api_p2p_update(data: Dict[str, Any], user: Dict[str, Any] = Depends(require_perm("system_manage"))):
    return update_p2p_config(data)


@app.websocket("/ws/p2p/{room_id}")
async def ws_p2p_signaling(websocket: WebSocket, room_id: str, role: str = Query(default="viewer")):
    await p2p_hub.connect(room_id, websocket, role=role)
    try:
        await websocket.send_json({"type": "joined", "room": room_id, "peers": p2p_hub.peer_count()})
        while True:
            msg = await websocket.receive_json()
            await p2p_hub.broadcast(room_id, websocket, msg)
    except WebSocketDisconnect:
        p2p_hub.disconnect(room_id, websocket)
    except Exception:
        p2p_hub.disconnect(room_id, websocket)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=5010, reload=True)
