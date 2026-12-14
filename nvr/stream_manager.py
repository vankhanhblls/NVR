import base64
import hashlib
import io
import math
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional

from PIL import Image, ImageDraw, ImageFont

from .ai_detector import ai_analyzer, cleanup_expired_motion_previews
from .database import SNAPSHOT_DIR, get_db, log_event
from .ffmpeg_finder import detect_ffmpeg, get_ffmpeg_path
from .security import decrypt_secret
from .storage_manager import enforce_storage_retention, get_active_storage_path


class DemoCameraState:
    def __init__(self, channel: int):
        self.channel = channel
        self.pan = 0.0
        self.tilt = 0.0
        self.zoom = 1.0
        self.motion_active = False
        self.last_motion_log = 0.0


class CameraLiveHub:
    """Persistent single-producer, multi-consumer frame hub per camera for instant Live View + 24/7 background AI."""

    def __init__(self, camera_id: int):
        self.camera_id = camera_id
        self.cond = threading.Condition()
        self.latest_frame: Optional[bytes] = None
        self.frame_seq: int = 0
        self.last_frame_at: float = 0.0
        self.started_at: float = time.time()
        self.status: str = "connecting"
        self.reconnect_count: int = 0
        self.stop_ev = threading.Event()
        self.proc: Optional[subprocess.Popen] = None
        self.thread: Optional[threading.Thread] = None

    def publish(self, jpg: bytes):
        with self.cond:
            self.latest_frame = jpg
            self.frame_seq += 1
            self.last_frame_at = time.time()
            self.status = "online"
            self.cond.notify_all()

    def kill_proc(self):
        proc = self.proc
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def stop(self):
        self.stop_ev.set()
        self.kill_proc()
        self.proc = None
        self.status = "offline"
        with self.cond:
            self.cond.notify_all()


class StreamManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._demo_states: Dict[int, DemoCameraState] = {}
        self._live_hubs: Dict[int, CameraLiveHub] = {}
        self._recorder_threads: Dict[int, threading.Thread] = {}
        self._recorder_stops: Dict[int, threading.Event] = {}
        self._recorder_procs: Dict[int, subprocess.Popen] = {}
        self._recorder_meta: Dict[int, Dict[str, Any]] = {}
        self._running = False
        self._retention_thread: Optional[threading.Thread] = None
        self._watchdog_thread: Optional[threading.Thread] = None

    def start(self):
        self._running = True
        self.sync_live_hubs()
        self.sync_recorders()
        self._retention_thread = threading.Thread(target=self._retention_loop, daemon=True)
        self._retention_thread.start()
        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, daemon=True)
        self._watchdog_thread.start()

    def get_live_quality_profile(self) -> Dict[str, Any]:
        """Read live_quality from settings ('sd', 'hd', 'fhd'). Defaults to 'hd' for sharp live view."""
        profile = "hd"
        try:
            with get_db() as conn:
                row = conn.execute("SELECT value FROM settings WHERE key = 'live_quality'").fetchone()
                if row and row["value"]:
                    profile = row["value"].strip().lower()
        except Exception:
            pass
        if profile == "fhd":
            return {"scale": "1920:-2", "qv": "2", "fps": "15", "name": "fhd"}
        if profile == "sd":
            return {"scale": "800:-2", "qv": "5", "fps": "10", "name": "sd"}
        return {"scale": "1280:-2", "qv": "3", "fps": "12", "name": "hd"}

    def get_camera_health(self, camera_id: int) -> Dict[str, Any]:
        with self._lock:
            hub = self._live_hubs.get(camera_id)
        if not hub:
            return {"status": "offline", "last_frame_age_sec": None, "reconnect_count": 0}
        now = time.time()
        age = round(now - hub.last_frame_at, 1) if hub.last_frame_at > 0 else None
        status = hub.status
        if age is not None and age > 18.0:
            status = "reconnecting"
        return {"status": status, "last_frame_age_sec": age, "reconnect_count": hub.reconnect_count}

    def restart_all_live_hubs(self):
        with self._lock:
            old_hubs = list(self._live_hubs.values())
            self._live_hubs.clear()
        for hub in old_hubs:
            hub.stop()
        self.sync_live_hubs()

    def _watchdog_loop(self):
        """Monitor all live hubs & recorders; auto-recover any frozen/stalled camera."""
        while self._running:
            for _ in range(10):
                if not self._running:
                    return
                time.sleep(1)

            now = time.time()
            # 1. Watchdog for Live Hubs
            with self._lock:
                hubs_snapshot = list(self._live_hubs.items())
            for cid, hub in hubs_snapshot:
                if hub.stop_ev.is_set():
                    continue
                # If worker thread unexpectedly died, restart hub
                if hub.thread and not hub.thread.is_alive():
                    self.restart_live_hub(cid)
                    continue
                # If no frame received for >20s (or >25s after startup), kill stalled FFmpeg so worker reconnects
                ref_time = hub.last_frame_at if hub.last_frame_at > 0 else hub.started_at
                threshold = 20.0 if hub.last_frame_at > 0 else 25.0
                if now - ref_time > threshold:
                    hub.status = "reconnecting"
                    hub.reconnect_count += 1
                    hub.started_at = now
                    hub.kill_proc()

            # 2. Watchdog for Recorders (kill stalled FFmpeg segment exceeding seg_sec + 45s)
            with self._lock:
                rec_items = list(self._recorder_meta.items())
            for cid, meta in rec_items:
                started = meta.get("started_at", 0)
                max_dur = meta.get("seg_sec", 300) + 45
                proc = meta.get("proc")
                if started > 0 and proc and proc.poll() is None and (now - started > max_dur):
                    try:
                        proc.terminate()
                        proc.wait(timeout=2)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass

    def stop(self):
        self._running = False
        with self._lock:
            for hub in self._live_hubs.values():
                hub.stop()
            self._live_hubs.clear()
            for ev in self._recorder_stops.values():
                ev.set()
            for proc in self._recorder_procs.values():
                try:
                    proc.terminate()
                except Exception:
                    pass
            self._recorder_stops.clear()
            self._recorder_procs.clear()

    def sync_live_hubs(self):
        """Ensure every enabled camera has 1 persistent background live/AI worker."""
        with get_db() as conn:
            cams = [dict(r) for r in conn.execute("SELECT * FROM cameras").fetchall()]
        active_ids = set()
        for cam in cams:
            if cam["enabled"]:
                cid = cam["id"]
                active_ids.add(cid)
                with self._lock:
                    if cid not in self._live_hubs:
                        hub = CameraLiveHub(cid)
                        hub.thread = threading.Thread(target=self._live_hub_worker, args=(hub,), daemon=True)
                        self._live_hubs[cid] = hub
                        hub.thread.start()
        with self._lock:
            for cid in list(self._live_hubs.keys()):
                if cid not in active_ids:
                    self._live_hubs.pop(cid).stop()

    def restart_live_hub(self, camera_id: int):
        with self._lock:
            old = self._live_hubs.pop(camera_id, None)
        if old:
            old.stop()
        self.sync_live_hubs()

    def _live_hub_worker(self, hub: CameraLiveHub):
        """Background 24/7 low-latency frame reader + AI Motion Detector for 1 camera."""
        while not hub.stop_ev.is_set() and self._running:
            with get_db() as conn:
                row = conn.execute("SELECT * FROM cameras WHERE id = ?", (hub.camera_id,)).fetchone()
            if not row or not row["enabled"]:
                break
            cam = dict(row)
            proto = (cam.get("protocol") or "RTSP").upper()
            plain_pass = decrypt_secret(cam.get("password", ""))
            cam["password"] = plain_pass
            url = _inject_credentials(cam["rtsp_url"], cam.get("username", ""), plain_pass)

            if proto == "DEMO" or (url and url.startswith("demo://")):
                jpg = self.render_demo_frame(cam, width=1280, height=720)
                hub.publish(jpg)
                time.sleep(0.15)
                continue

            if proto == "HTTP_MJPEG":
                for raw_frame in self._http_mjpeg_raw(cam, hub.stop_ev):
                    annotated = ai_analyzer.analyze_and_annotate(cam, raw_frame)
                    hub.publish(annotated)
                time.sleep(2)
                continue

            if proto == "HTTP_SNAPSHOT":
                req = self._build_http_request(url, cam.get("username", ""), plain_pass)
                try:
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        jpg = resp.read()
                    if jpg.startswith(b"\xff\xd8"):
                        hub.publish(ai_analyzer.analyze_and_annotate(cam, jpg))
                except Exception:
                    pass
                time.sleep(0.5)
                continue

            ffmpeg_exe = get_ffmpeg_path()
            if not ffmpeg_exe or not url:
                hub.status = "offline"
                hub.publish(self.render_status_frame(f"NO FFMPEG - {cam['name']}", "Kiem tra FFmpeg hoac link RTSP"))
                time.sleep(3)
                continue

            qprof = self.get_live_quality_profile()
            cmd = [
                ffmpeg_exe,
                "-loglevel", "error",
                "-fflags", "nobuffer+discardcorrupt",
                "-flags", "low_delay",
                "-analyzeduration", "1500000",
                "-probesize", "1500000",
                "-threads", "2",
                "-rtsp_transport", "tcp",
                "-rw_timeout", "10000000",
                "-i", url,
                "-f", "image2pipe",
                "-vcodec", "mjpeg",
                "-q:v", qprof["qv"],
                "-vf", f"scale={qprof['scale']}",
                "-r", qprof["fps"],
                "pipe:1",
            ]
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            hub.proc = proc
            last_cfg_refresh = time.time()
            try:
                buf = b""
                while not hub.stop_ev.is_set() and self._running:
                    chunk = proc.stdout.read(16384) if proc.stdout else b""
                    if not chunk:
                        break
                    buf += chunk
                    if len(buf) > 4_000_000:
                        buf = b""
                        continue
                    # Refresh AI/camera settings every 5s so UI changes apply immediately
                    if time.time() - last_cfg_refresh > 5.0:
                        last_cfg_refresh = time.time()
                        with get_db() as conn:
                            r2 = conn.execute("SELECT * FROM cameras WHERE id = ?", (hub.camera_id,)).fetchone()
                            if r2:
                                cam = dict(r2)
                    while True:
                        start = buf.find(b"\xff\xd8")
                        if start == -1:
                            break
                        end = buf.find(b"\xff\xd9", start + 2)
                        if end == -1:
                            break
                        jpg = buf[start : end + 2]
                        buf = buf[end + 2 :]
                        annotated = ai_analyzer.analyze_and_annotate(cam, jpg)
                        hub.publish(annotated)
            finally:
                try:
                    proc.terminate()
                    proc.wait(timeout=1)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                hub.proc = None

            if not hub.stop_ev.is_set():
                time.sleep(2)

    def _http_mjpeg_raw(self, cam: Dict[str, Any], stop_ev: threading.Event) -> Generator[bytes, None, None]:
        req = self._build_http_request(cam["rtsp_url"], cam.get("username", ""), cam.get("password", ""))
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                buf = b""
                while not stop_ev.is_set():
                    chunk = resp.read(4096)
                    if not chunk:
                        break
                    buf += chunk
                    start = buf.find(b"\xff\xd8")
                    end = buf.find(b"\xff\xd9", start + 2) if start != -1 else -1
                    if start != -1 and end != -1:
                        jpg = buf[start : end + 2]
                        buf = buf[end + 2 :]
                        yield jpg
        except Exception:
            return

    def _retention_loop(self):
        while self._running:
            try:
                enforce_storage_retention()
                cleanup_expired_motion_previews()
            except Exception:
                pass
            for _ in range(60):
                if not self._running:
                    break
                time.sleep(1)

    def _get_demo_state(self, channel: int) -> DemoCameraState:
        with self._lock:
            if channel not in self._demo_states:
                self._demo_states[channel] = DemoCameraState(channel)
            return self._demo_states[channel]

    def ptz_command(self, camera_id: int, action: str, speed: int = 5, preset: Optional[int] = None) -> Dict[str, Any]:
        with get_db() as conn:
            cam = conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if not cam:
            raise ValueError("Camera không tồn tại")

        state = self._get_demo_state(cam["channel"])
        step = max(1, min(10, speed)) * 4.0
        if action == "left":
            state.pan = max(-120, state.pan - step)
        elif action == "right":
            state.pan = min(120, state.pan + step)
        elif action == "up":
            state.tilt = max(-80, state.tilt - step)
        elif action == "down":
            state.tilt = min(80, state.tilt + step)
        elif action == "zoom_in":
            state.zoom = min(3.0, round(state.zoom + 0.2, 2))
        elif action == "zoom_out":
            state.zoom = max(1.0, round(state.zoom - 0.2, 2))
        elif action == "home":
            state.pan, state.tilt, state.zoom = 0.0, 0.0, 1.0
        elif action == "preset" and preset is not None:
            state.pan = ((preset % 5) - 2) * 35.0
            state.tilt = ((preset % 3) - 1) * 20.0

        log_event(
            "ptz",
            f"PTZ {action.upper()} (speed={speed}) trên {cam['name']}",
            severity="info",
            camera_id=cam["id"],
            channel=cam["channel"],
            camera_name=cam["name"],
        )
        return {"ok": True, "pan": state.pan, "tilt": state.tilt, "zoom": state.zoom}

    def render_demo_frame(self, cam: Dict[str, Any], width: int = 640, height: int = 360, log_motion: bool = True) -> bytes:
        """Render a realistic Dahua-style live surveillance frame for Demo/Virtual cameras."""
        ch = cam["channel"]
        state = self._get_demo_state(ch)
        t = time.time()

        # Subtle color palette per channel
        bg_palettes = [
            (18, 24, 34),
            (20, 28, 26),
            (26, 22, 30),
            (22, 25, 32),
        ]
        bg = bg_palettes[(ch - 1) % len(bg_palettes)]
        img = Image.new("RGB", (width, height), bg)
        draw = ImageDraw.Draw(img)

        # Perspective floor grid shifted by PTZ pan/tilt
        ox = int(state.pan)
        oy = int(state.tilt)
        horizon = int(height * 0.42) + oy
        draw.rectangle([0, max(0, horizon), width, height], fill=(bg[0] + 6, bg[1] + 8, bg[2] + 10))
        for i in range(-6, 12):
            x_top = int(width / 2 + i * 45 + ox * 0.5)
            x_bot = int(width / 2 + i * 110 + ox)
            draw.line([(x_top, max(0, horizon)), (x_bot, height)], fill=(40, 52, 68), width=1)
        for j in range(1, 6):
            y = horizon + int((height - horizon) * (j / 6.0) ** 1.3)
            if 0 <= y < height:
                draw.line([(0, y), (width, y)], fill=(38, 48, 62), width=1)

        # Simulated moving object (person/vehicle)
        phase = (t * (0.45 + ch * 0.08) + ch * 1.7) % (2 * math.pi)
        mx = int(width * 0.5 + math.sin(phase) * (width * 0.34) + ox * 0.6)
        my = int(height * 0.65 + math.cos(phase * 2) * 28 + oy * 0.4)
        bw, bh = int(38 * state.zoom), int(64 * state.zoom)

        # Draw silhouette + AI/Motion green/yellow bounding box
        draw.rectangle([mx - bw // 2, my - bh // 2, mx + bw // 2, my + bh // 2], fill=(64, 96, 130))
        draw.ellipse([mx - bw // 4, my - bh // 2 - 14, mx + bw // 4, my - bh // 2], fill=(95, 130, 165))

        motion_now = abs(math.sin(phase)) > 0.72
        state.motion_active = motion_now
        box_color = (245, 158, 11) if motion_now else (34, 197, 94)
        draw.rectangle([mx - bw // 2 - 6, my - bh // 2 - 18, mx + bw // 2 + 6, my + bh // 2 + 6], outline=box_color, width=2)
        draw.text((mx - bw // 2 - 6, my - bh // 2 - 32), "MOTION 94%" if motion_now else "TRACKING", fill=box_color)

        # Trigger occasional motion event log in DB
        if log_motion and motion_now and cam.get("record_mode") in ("motion", "continuous") and (t - state.last_motion_log > 45):
            state.last_motion_log = t
            log_event(
                "motion",
                f"Phát hiện chuyển động trên {cam['name']}",
                severity="warning",
                camera_id=cam["id"],
                channel=ch,
                camera_name=cam["name"],
            )

        # Dahua OSD Top-Left: Timestamp
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        draw.rectangle([8, 8, 225, 32], fill=(0, 0, 0))
        draw.text((14, 14), f"{now_str}  {cam.get('fps', 15)}fps", fill=(230, 240, 255))

        # Top-Right: REC indicator
        if cam.get("is_recording") or cam.get("record_mode") != "off":
            if int(t * 2) % 2 == 0:
                draw.ellipse([width - 78, 13, width - 66, 25], fill=(239, 68, 68))
            draw.text((width - 60, 13), "REC", fill=(239, 68, 68))

        # Bottom-Left: Channel Name & Protocol
        draw.rectangle([8, height - 32, 280, height - 8], fill=(0, 0, 0))
        draw.text((14, height - 26), f"{cam['name']} [{cam['protocol']}]", fill=(220, 232, 245))

        # Bottom-Right: Resolution & PTZ info
        ptz_txt = f"PTZ:{int(state.pan)},{int(state.tilt)} x{state.zoom:.1f}" if cam.get("ptz_enabled") else cam.get("resolution", "1080P")
        draw.rectangle([width - 155, height - 32, width - 8, height - 8], fill=(0, 0, 0))
        draw.text((width - 148, height - 26), ptz_txt, fill=(148, 163, 184))

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=72)
        return buf.getvalue()

    def render_status_frame(self, title: str, subtitle: str, width: int = 640, height: int = 360) -> bytes:
        img = Image.new("RGB", (width, height), (15, 18, 25))
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 20, width - 20, height - 20], outline=(45, 55, 72), width=2)
        draw.text((width // 2 - 110, height // 2 - 20), title, fill=(239, 68, 68))
        draw.text((width // 2 - 150, height // 2 + 10), subtitle, fill=(148, 163, 184))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=75)
        return buf.getvalue()

    def mjpeg_generator(self, camera_id: int) -> Generator[bytes, None, None]:
        """Instant-on MJPEG consumer reading directly from the persistent CameraLiveHub (<50ms latency)."""
        self.sync_live_hubs()
        with self._lock:
            hub = self._live_hubs.get(camera_id)
        if not hub:
            frame = self.render_status_frame("CHANNEL OFFLINE", f"Camera ID {camera_id} is disabled or not found")
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
            return

        last_seq = -1
        # Immediately send cached latest frame if available (instant video on open!)
        if hub.latest_frame:
            last_seq = hub.frame_seq
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + hub.latest_frame + b"\r\n"

        while self._running and not hub.stop_ev.is_set():
            with hub.cond:
                if hub.frame_seq == last_seq:
                    hub.cond.wait(timeout=3.0)
                if hub.frame_seq != last_seq and hub.latest_frame:
                    last_seq = hub.frame_seq
                    frame = hub.latest_frame
                else:
                    frame = None
            if frame:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"

    def _build_http_request(self, url: str, username: str = "", password: str = "") -> urllib.request.Request:
        req = urllib.request.Request(url)
        if username or password:
            token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
            req.add_header("Authorization", f"Basic {token}")
        return req

    def _http_mjpeg_generator(self, cam: Dict[str, Any]) -> Generator[bytes, None, None]:
        """Stream non-RTSP HTTP MJPEG cameras directly with Basic Auth."""
        url = cam["rtsp_url"]
        req = self._build_http_request(url, cam.get("username", ""), cam.get("password", ""))
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                buf = b""
                while True:
                    chunk = resp.read(4096)
                    if not chunk:
                        break
                    buf += chunk
                    start = buf.find(b"\xff\xd8")
                    end = buf.find(b"\xff\xd9")
                    if start != -1 and end != -1 and end > start:
                        jpg = buf[start : end + 2]
                        buf = buf[end + 2 :]
                        jpg = ai_analyzer.analyze_and_annotate(cam, jpg)
                        yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
        except Exception as e:
            frame = self.render_status_frame("HTTP MJPEG ERROR", str(e)[:60])
            while True:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                time.sleep(2.0)

    def _http_snapshot_generator(self, cam: Dict[str, Any]) -> Generator[bytes, None, None]:
        """Stream non-RTSP HTTP Snapshot (JPEG polling) cameras with Basic Auth."""
        url = cam["rtsp_url"]
        while True:
            try:
                req = self._build_http_request(url, cam.get("username", ""), cam.get("password", ""))
                with urllib.request.urlopen(req, timeout=5) as resp:
                    jpg = resp.read()
                if jpg.startswith(b"\xff\xd8"):
                    yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
            except Exception as e:
                frame = self.render_status_frame("HTTP SNAPSHOT ERROR", str(e)[:60])
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                time.sleep(2.0)
            time.sleep(0.5)

    def capture_snapshot(self, camera_id: int) -> Dict[str, Any]:
        with get_db() as conn:
            cam_row = conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if not cam_row:
            raise ValueError("Camera không tồn tại")
        cam = dict(cam_row)

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"CH{cam['channel']:02d}_{ts}.jpg"
        out_path = SNAPSHOT_DIR / filename

        if cam["protocol"].upper() == "DEMO" or cam["rtsp_url"].startswith("demo://"):
            jpg = self.render_demo_frame(cam, width=1280, height=720)
            out_path.write_bytes(jpg)
        elif get_ffmpeg_path():
            cmd = [
                get_ffmpeg_path(),
                "-y",
                "-rtsp_transport",
                "tcp",
                "-i",
                _inject_credentials(cam["rtsp_url"], cam.get("username", ""), decrypt_secret(cam.get("password", ""))),
                "-frames:v",
                "1",
                "-q:v",
                "3",
                str(out_path),
            ]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        else:
            jpg = self.render_status_frame(cam["name"], "RTSP Snapshot requires FFmpeg")
            out_path.write_bytes(jpg)

        log_event(
            "snapshot",
            f"Đã chụp ảnh nhanh (Snapshot) kênh {cam['name']}",
            severity="info",
            camera_id=cam["id"],
            channel=cam["channel"],
            camera_name=cam["name"],
            snapshot_path=f"/snapshots/{filename}",
        )
        return {"filename": filename, "url": f"/snapshots/{filename}", "path": str(out_path)}

    def _seed_demo_recordings_if_empty(self):
        """Seed sample timeline recordings for today so Playback & 24h Timeline work immediately."""
        with get_db() as conn:
            count = conn.execute("SELECT COUNT(*) FROM recordings").fetchone()[0]
            if count > 0:
                return
            cams = conn.execute("SELECT * FROM cameras WHERE protocol = 'DEMO'").fetchall()
            if not cams:
                return

            storage_root = get_active_storage_path()
            today = datetime.now().replace(minute=0, second=0, microsecond=0)
            for cam in cams:
                ch_dir = storage_root / f"CH{cam['channel']:02d}" / today.strftime("%Y-%m-%d")
                ch_dir.mkdir(parents=True, exist_ok=True)
                # Create 6 sample segments over the past few hours
                for offset_h in range(1, 7):
                    seg_start = today - timedelta(hours=offset_h)
                    seg_end = seg_start + timedelta(minutes=30)
                    rtype = "motion" if (offset_h % 2 == 0) else "continuous"
                    fname = f"{seg_start.strftime('%H-%M-%S')}_{rtype}.jpg"
                    fpath = ch_dir / fname
                    # Save a real thumbnail/frame for demo playback preview
                    jpg = self.render_demo_frame(dict(cam), width=640, height=360, log_motion=False)
                    fpath.write_bytes(jpg)
                    conn.execute(
                        """INSERT INTO recordings
                        (camera_id, channel, file_path, start_time, end_time, duration_sec, file_size, record_type, thumbnail_path)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            cam["id"],
                            cam["channel"],
                            str(fpath),
                            seg_start.isoformat(timespec="seconds"),
                            seg_end.isoformat(timespec="seconds"),
                            1800,
                            len(jpg),
                            rtype,
                            str(fpath),
                        ),
                    )

    def h264_live_generator(self, camera_id: int) -> Generator[bytes, None, None]:
        """Server-side H.265 -> H.264 fragmented MP4 transcoding for browser <video> playback."""
        ffmpeg_exe = get_ffmpeg_path()
        if not ffmpeg_exe:
            return
        with get_db() as conn:
            cam_row = conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if not cam_row:
            return
        cam = dict(cam_row)
        plain_pass = decrypt_secret(cam.get("password", ""))
        url = _inject_credentials(cam["rtsp_url"], cam.get("username", ""), plain_pass)
        cmd = [
            ffmpeg_exe,
            "-rtsp_transport", "tcp",
            "-i", url,
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-crf", "26",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "-f", "mp4",
            "pipe:1",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while True:
                chunk = proc.stdout.read(16384) if proc.stdout else b""
                if not chunk:
                    break
                yield chunk
        finally:
            proc.terminate()

    def transcode_file_to_h264(self, file_path: str) -> Generator[bytes, None, None]:
        """Server-side on-the-fly H.265 -> H.264 fragmented MP4 transcoding for browser Playback."""
        ffmpeg_exe = get_ffmpeg_path()
        if not ffmpeg_exe:
            return
        cmd = [
            ffmpeg_exe,
            "-i", file_path,
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "26",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "-f", "mp4",
            "pipe:1",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while True:
                chunk = proc.stdout.read(32768) if proc.stdout else b""
                if not chunk:
                    break
                yield chunk
        finally:
            proc.terminate()

    def reboot_camera(self, camera_id: int) -> Dict[str, Any]:
        """Send ONVIF SystemReboot to camera hardware and restart NVR recorder worker."""
        with get_db() as conn:
            cam_row = conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if not cam_row:
            raise ValueError("Camera không tồn tại")
        cam = dict(cam_row)
        ip = (cam.get("ip") or "").strip()
        user = cam.get("username") or "admin"
        pwd = decrypt_secret(cam.get("password") or "")

        onvif_sent = False
        if ip:
            for path in ("/onvif/device_service", ":8080/onvif/device_service", ":8899/onvif/device_service"):
                url = f"http://{ip}{path}" if path.startswith("/") else f"http://{ip}{path}"
                try:
                    _onvif_soap_call(
                        url,
                        '<SystemReboot xmlns="http://www.onvif.org/ver10/device/wsdl"/>',
                        user,
                        pwd,
                        timeout=3.0,
                    )
                    onvif_sent = True
                    break
                except Exception:
                    continue

        self.restart_live_hub(camera_id)
        self.restart_recorder(camera_id)
        msg = (
            f"Đã gửi lệnh ONVIF Reboot tới {cam['name']} ({ip}) và khởi động lại luồng ghi hình"
            if onvif_sent
            else f"Đã khởi động lại luồng & tiến trình ghi hình cho {cam['name']} (Camera không phản hồi ONVIF Reboot)"
        )
        log_event("camera_reboot", msg, severity="warning", camera_id=camera_id, channel=cam["channel"], camera_name=cam["name"])
        return {"ok": True, "onvif_reboot_sent": onvif_sent, "message": msg}

    def restart_recorder(self, camera_id: int):
        """Isolated restart for ONLY camera_id; never touches or interrupts other cameras."""
        proc_to_stop = None
        with self._lock:
            ev = self._recorder_stops.pop(camera_id, None)
            if ev:
                ev.set()
            proc_to_stop = self._recorder_procs.pop(camera_id, None)
            self._recorder_threads.pop(camera_id, None)

        if proc_to_stop:
            try:
                proc_to_stop.terminate()
                proc_to_stop.wait(timeout=2)
            except Exception:
                try:
                    proc_to_stop.kill()
                except Exception:
                    pass

        # Re-start ONLY this single camera if enabled & recording
        if not get_ffmpeg_path():
            return
        with get_db() as conn:
            row = conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if not row:
            return
        cam = dict(row)
        if cam["enabled"] and cam["record_mode"] != "off" and cam["protocol"].upper() != "DEMO":
            stop_ev = threading.Event()
            t = threading.Thread(target=self._rtsp_record_worker, args=(cam, stop_ev), daemon=True)
            with self._lock:
                self._recorder_stops[camera_id] = stop_ev
                self._recorder_threads[camera_id] = t
            t.start()

    def sync_recorders(self):
        """Start/stop background FFmpeg recorders for real RTSP cameras."""
        if not get_ffmpeg_path():
            return
        with get_db() as conn:
            cams = [dict(r) for r in conn.execute("SELECT * FROM cameras").fetchall()]

        active_ids = set()
        for cam in cams:
            if cam["enabled"] and cam["record_mode"] != "off" and cam["protocol"].upper() != "DEMO":
                active_ids.add(cam["id"])
                if cam["id"] not in self._recorder_threads:
                    stop_ev = threading.Event()
                    t = threading.Thread(target=self._rtsp_record_worker, args=(cam, stop_ev), daemon=True)
                    with self._lock:
                        self._recorder_stops[cam["id"]] = stop_ev
                        self._recorder_threads[cam["id"]] = t
                    t.start()

        # Stop removed/disabled recorders
        with self._lock:
            for cid in list(self._recorder_stops.keys()):
                if cid not in active_ids:
                    self._recorder_stops[cid].set()
                    proc = self._recorder_procs.pop(cid, None)
                    if proc:
                        try:
                            proc.terminate()
                        except Exception:
                            pass
                    self._recorder_stops.pop(cid, None)
                    self._recorder_threads.pop(cid, None)

    def _rtsp_record_worker(self, cam: Dict[str, Any], stop_ev: threading.Event):
        seg_sec = int(cam.get("segment_sec") or 300)
        codec = (cam.get("compress_codec") or "copy").lower()
        crf = str(cam.get("compress_crf") or 28)
        preset = cam.get("compress_preset") or "veryfast"
        rec_audio = int(cam.get("record_audio") if cam.get("record_audio") is not None else 1)
        plain_pass = decrypt_secret(cam.get("password", ""))

        while not stop_ev.is_set() and self._running:
            storage_root = get_active_storage_path()
            now = datetime.now()
            day_dir = storage_root / f"CH{cam['channel']:02d}" / now.strftime("%Y-%m-%d")
            day_dir.mkdir(parents=True, exist_ok=True)
            out_file = day_dir / f"{now.strftime('%H-%M-%S')}_{cam['record_mode']}.mp4"
            ffmpeg_exe = get_ffmpeg_path()
            if not ffmpeg_exe:
                time.sleep(10)
                continue

            cmd = [
                ffmpeg_exe,
                "-y",
                "-loglevel", "error",
                "-rtsp_transport",
                "tcp",
                "-rw_timeout",
                "15000000",
                "-i",
                _inject_credentials(cam["rtsp_url"], cam.get("username", ""), plain_pass),
                "-t",
                str(seg_sec),
            ]
            if codec == "h265":
                cmd += ["-c:v", "libx265", "-crf", crf, "-preset", preset, "-tag:v", "hvc1"]
            elif codec == "h264":
                cmd += ["-c:v", "libx264", "-crf", crf, "-preset", preset]
            else:
                cmd += ["-c:v", "copy"]

            if rec_audio:
                cmd += ["-c:a", "aac", "-b:a", "64k"]
            else:
                cmd += ["-an"]

            cmd += ["-movflags", "+faststart", str(out_file)]
            start_dt = datetime.now()
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with self._lock:
                self._recorder_procs[cam["id"]] = proc
                self._recorder_meta[cam["id"]] = {"proc": proc, "started_at": time.time(), "seg_sec": seg_sec}
            try:
                proc.wait()
            finally:
                with self._lock:
                    if self._recorder_procs.get(cam["id"]) is proc:
                        self._recorder_procs.pop(cam["id"], None)
                    if self._recorder_meta.get(cam["id"], {}).get("proc") is proc:
                        self._recorder_meta.pop(cam["id"], None)
            end_dt = datetime.now()

            if out_file.exists() and out_file.stat().st_size > 1024:
                duration = max(1, int((end_dt - start_dt).total_seconds()))
                with get_db() as conn:
                    conn.execute(
                        """INSERT INTO recordings
                        (camera_id, channel, file_path, start_time, end_time, duration_sec, file_size, record_type, thumbnail_path)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, '')""",
                        (
                            cam["id"],
                            cam["channel"],
                            str(out_file),
                            start_dt.isoformat(timespec="seconds"),
                            end_dt.isoformat(timespec="seconds"),
                            duration,
                            out_file.stat().st_size,
                            cam["record_mode"],
                        ),
                    )
            else:
                time.sleep(5)


def _inject_credentials(url: str, username: str = "", password: str = "") -> str:
    """Inject username:password into rtsp:// or http:// URL if not already present."""
    if not url or not username or "@" in url.split("://", 1)[-1].split("/", 1)[0]:
        return url
    if "://" not in url:
        return url
    scheme, rest = url.split("://", 1)
    user_enc = urllib.parse.quote(username, safe="")
    pass_enc = urllib.parse.quote(password or "", safe="")
    return f"{scheme}://{user_enc}:{pass_enc}@{rest}"


def _build_wsse_header(username: str, password: str) -> str:
    nonce_raw = os.urandom(16)
    nonce_b64 = base64.b64encode(nonce_raw).decode("ascii")
    created = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    digest_raw = hashlib.sha1(nonce_raw + created.encode("utf-8") + password.encode("utf-8")).digest()
    digest_b64 = base64.b64encode(digest_raw).decode("ascii")
    return f"""
    <s:Header>
      <Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">
        <UsernameToken>
          <Username>{username}</Username>
          <Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">{digest_b64}</Password>
          <Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">{nonce_b64}</Nonce>
          <Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{created}</Created>
        </UsernameToken>
      </Security>
    </s:Header>"""


def _onvif_soap_call(url: str, body_xml: str, username: str, password: str, timeout: float = 4.0) -> str:
    header = _build_wsse_header(username, password) if username else ""
    envelope = f"""<?xml version="1.0" encoding="UTF-8"?>
    <s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">
      {header}
      <s:Body>{body_xml}</s:Body>
    </s:Envelope>""".encode("utf-8")
    req = urllib.request.Request(
        url,
        data=envelope,
        headers={"Content-Type": "application/soap+xml; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _probe_onvif_rtsp(ip: str, xaddr: str, username: str, password: str) -> List[str]:
    """Fetch real RTSP stream URIs from an ONVIF camera using GetCapabilities -> GetProfiles -> GetStreamUri."""
    media_url = xaddr or f"http://{ip}/onvif/device_service"
    try:
        cap_xml = _onvif_soap_call(
            media_url,
            '<GetCapabilities xmlns="http://www.onvif.org/ver10/device/wsdl"><Category>Media</Category></GetCapabilities>',
            username,
            password,
        )
        m = re.search(r"<[^:>]*Media[^>]*>.*?<[^:>]*XAddr[^>]*>(https?://[^<]+)</", cap_xml, re.S)
        if m:
            media_url = m.group(1).strip()
    except Exception:
        media_url = f"http://{ip}/onvif/media_service"

    uris: List[str] = []
    try:
        prof_xml = _onvif_soap_call(
            media_url,
            '<GetProfiles xmlns="http://www.onvif.org/ver10/media/wsdl"/>',
            username,
            password,
        )
        tokens = re.findall(r'Profiles[^>]*token="([^"]+)"', prof_xml)
        for tok in tokens[:2]:
            uri_xml = _onvif_soap_call(
                media_url,
                f"""<GetStreamUri xmlns="http://www.onvif.org/ver10/media/wsdl">
                  <StreamSetup>
                    <Stream xmlns="http://www.onvif.org/ver10/schema">RTP-Unicast</Stream>
                    <Transport xmlns="http://www.onvif.org/ver10/schema"><Protocol>RTSP</Protocol></Transport>
                  </StreamSetup>
                  <ProfileToken>{tok}</ProfileToken>
                </GetStreamUri>""",
                username,
                password,
            )
            um = re.search(r"<[^:>]*Uri[^>]*>(rtsp://[^<]+)</", uri_xml)
            if um:
                uris.append(um.group(1).strip().replace("&amp;", "&"))
    except Exception:
        pass
    return uris


def probe_camera_stream(
    ip: str,
    port: int = 554,
    username: str = "admin",
    password: str = "",
    xaddr: str = "",
    protocol: str = "ONVIF",
) -> Dict[str, Any]:
    """
    Step 2 after discovering IP: probe ONVIF SOAP or common RTSP/HTTP templates using credentials
    to obtain the actual stream URL.
    """
    ip = ip.strip()
    proto = (protocol or "ONVIF").upper()

    # 1. Try real ONVIF SOAP GetStreamUri first
    if proto in ("ONVIF", "RTSP"):
        onvif_uris = _probe_onvif_rtsp(ip, xaddr, username, password)
        if onvif_uris:
            main_url = _inject_credentials(onvif_uris[0], username, password)
            sub_url = _inject_credentials(onvif_uris[1], username, password) if len(onvif_uris) > 1 else ""
            return {
                "ok": True,
                "method": "ONVIF_SOAP",
                "rtsp_url": main_url,
                "sub_rtsp_url": sub_url,
                "candidates": [_inject_credentials(u, username, password) for u in onvif_uris],
                "message": f"Đã lấy thành công {len(onvif_uris)} luồng RTSP trực tiếp từ ONVIF!",
            }

    # 2. Fallback: build common RTSP / HTTP templates and test if port is reachable
    if proto == "HTTP_MJPEG":
        candidates = [
            f"http://{ip}:{port if port != 554 else 80}/video",
            f"http://{ip}:{port if port != 554 else 80}/mjpeg",
            f"http://{ip}:{port if port != 554 else 80}/cgi-bin/mjpg/video.cgi?channel=1&subtype=1",
        ]
        return {
            "ok": True,
            "method": "HTTP_TEMPLATE",
            "rtsp_url": candidates[0],
            "sub_rtsp_url": "",
            "candidates": candidates,
            "message": "Đã tạo đường dẫn HTTP MJPEG (sử dụng Tài khoản/Mật khẩu Basic Auth).",
        }

    if proto == "HTTP_SNAPSHOT":
        candidates = [
            f"http://{ip}:{port if port != 554 else 80}/cgi-bin/snapshot.cgi?channel=1",
            f"http://{ip}:{port if port != 554 else 80}/ISAPI/Streaming/channels/101/picture",
            f"http://{ip}:{port if port != 554 else 80}/snapshot.jpg",
        ]
        return {
            "ok": True,
            "method": "HTTP_TEMPLATE",
            "rtsp_url": candidates[0],
            "sub_rtsp_url": "",
            "candidates": candidates,
            "message": "Đã tạo đường dẫn HTTP Snapshot (sử dụng Tài khoản/Mật khẩu Basic Auth).",
        }

    templates = [
        f"rtsp://{ip}:{port}/cam/realmonitor?channel=1&subtype=0",  # Dahua / Imou
        f"rtsp://{ip}:{port}/H264?ch=1&subtype=0",                  # HeroSpeed / Longse
        f"rtsp://{ip}:{port}/ch0_0.264",                            # HeroSpeed / XM
        f"rtsp://{ip}:{port}/Streaming/Channels/101",               # Hikvision / Ezviz
        f"rtsp://{ip}:{port}/stream0",                              # HeroSpeed / Generic
        f"rtsp://{ip}:{port}/stream1",                              # TP-Link / Tapo / Generic
        f"rtsp://{ip}:{port}/h264/ch1/main/av_stream",              # Generic H264
        f"rtsp://{ip}:{port}/live/ch00_0",                          # Yoosee / Generic
    ]
    candidates = [_inject_credentials(t, username, password) for t in templates]

    # Actively verify which candidate URL actually streams video via FFmpeg
    ffmpeg_exe = get_ffmpeg_path()
    verified_url = None
    if ffmpeg_exe:
        for cand in candidates:
            try:
                r = subprocess.run(
                    [ffmpeg_exe, "-rtsp_transport", "tcp", "-i", cand, "-t", "1", "-f", "null", "-"],
                    capture_output=True,
                    text=True,
                    timeout=4,
                )
                if r.returncode == 0:
                    verified_url = cand
                    break
            except Exception:
                continue

    if verified_url:
        return {
            "ok": True,
            "method": "FFMPEG_VERIFIED",
            "rtsp_url": verified_url,
            "sub_rtsp_url": "",
            "candidates": [verified_url] + [c for c in candidates if c != verified_url],
            "message": f"Đã dò và xác thực thành công luồng RTSP hoạt động: {verified_url}",
        }

    return {
        "ok": True,
        "method": "RTSP_TEMPLATE",
        "rtsp_url": candidates[0],
        "sub_rtsp_url": _inject_credentials(f"rtsp://{ip}:{port}/cam/realmonitor?channel=1&subtype=1", username, password),
        "candidates": candidates,
        "message": "Không phản hồi ONVIF SOAP; đã sinh danh sách RTSP phổ biến (Dahua/HeroSpeed/Hikvision/Generic) để bạn chọn.",
    }


def discover_onvif_cameras(timeout: float = 2.0) -> List[Dict[str, Any]]:
    """Discover ONVIF IP cameras on the local network via WS-Discovery UDP multicast (IP first, RTSP probed after auth)."""
    probe_msg = f"""<?xml version="1.0" encoding="UTF-8"?>
    <e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"
        xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing"
        xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
        xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
      <e:Header>
        <w:MessageID>uuid:{uuid.uuid4()}</w:MessageID>
        <w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>
        <w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>
      </e:Header>
      <e:Body>
        <d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe>
      </e:Body>
    </e:Envelope>""".encode("utf-8")

    found: Dict[str, Dict[str, Any]] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.settimeout(timeout)
    try:
        sock.sendto(probe_msg, ("239.255.255.250", 3702))
        end_time = time.time() + timeout
        while time.time() < end_time:
            try:
                data, addr = sock.recvfrom(8192)
                ip = addr[0]
                if ip not in found:
                    text = data.decode("utf-8", errors="ignore")
                    xaddr_match = re.search(r"https?://[^\s<]+", text)
                    name_match = re.search(r"onvif://www\.onvif\.org/name/([^\s<]+)", text)
                    cam_name = urllib.parse.unquote(name_match.group(1)) if name_match else f"IP Camera ({ip})"
                    found[ip] = {
                        "ip": ip,
                        "port": 554,
                        "protocol": "ONVIF",
                        "xaddr": xaddr_match.group(0) if xaddr_match else f"http://{ip}/onvif/device_service",
                        "name": cam_name,
                    }
            except socket.timeout:
                break
            except Exception:
                break
    except Exception:
        pass
    finally:
        sock.close()
    return list(found.values())


stream_manager = StreamManager()
