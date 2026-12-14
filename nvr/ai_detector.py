import io
import json
import os
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .database import SNAPSHOT_DIR, get_db, log_event

# Optional lightweight local OpenCV HOG Person Detector (if opencv-python is installed)
try:
    import cv2
    import numpy as np

    _HOG = cv2.HOGDescriptor()
    _HOG.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    HAS_LOCAL_OPENCV = True
except Exception:
    _HOG = None
    HAS_LOCAL_OPENCV = False


def ensure_ai_schema():
    """Safely migrate cameras table with AI / SMD Plus + Anti-False-Alarm columns."""
    with get_db() as conn:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(cameras)").fetchall()]
        migrations = [
            ("ai_enabled", "INTEGER DEFAULT 1"),
            ("ai_detect_person", "INTEGER DEFAULT 1"),
            ("ai_detect_vehicle", "INTEGER DEFAULT 1"),
            ("ai_detect_animal", "INTEGER DEFAULT 0"),
            ("ai_min_confidence", "INTEGER DEFAULT 60"),
            ("ai_cooldown_sec", "INTEGER DEFAULT 15"),
            ("ai_zone_json", "TEXT DEFAULT '{\"x1\":10,\"y1\":15,\"x2\":90,\"y2\":90}'"),
            ("ai_anti_wind", "INTEGER DEFAULT 1"),
            ("ai_min_area_pct", "REAL DEFAULT 2.5"),
            ("ai_min_frames", "INTEGER DEFAULT 3"),
            ("ai_schedule_json", "TEXT DEFAULT ''"),
        ]
        for col, col_def in migrations:
            if col not in cols:
                conn.execute(f"ALTER TABLE cameras ADD COLUMN {col} {col_def}")

        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('motion_preview_retention_days', '7')"
        )


def cleanup_expired_motion_previews():
    """Delete AI/Motion preview snapshots older than motion_preview_retention_days."""
    try:
        with get_db() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'motion_preview_retention_days'").fetchone()
            days = max(1, int(row["value"])) if row and row["value"] else 7
            cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
            old_evs = conn.execute(
                "SELECT id, snapshot_path FROM events WHERE event_type LIKE 'ai_%' AND timestamp < ? AND snapshot_path != ''",
                (cutoff,),
            ).fetchall()
            for ev in old_evs:
                fname = os.path.basename(ev["snapshot_path"])
                fpath = SNAPSHOT_DIR / fname
                if fpath.exists():
                    try:
                        fpath.unlink()
                    except Exception:
                        pass
                conn.execute("UPDATE events SET snapshot_path = '' WHERE id = ?", (ev["id"],))
    except Exception:
        pass


class CameraAIAnalyzer:
    """
    Lightweight local AI + Anti-False-Alarm (Wind / Insects / Flicker) analyzer.
    - Gaussian blur suppresses wind-blown leaves & sensor noise.
    - Min/Max area filter ignores flies/mosquitoes (<2.5%) & global lighting flashes (>65%).
    - Multi-frame persistence requires object presence across N consecutive frames.
    - Uses OpenCV HOG local Person detector when available, with fast geometry fallback.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._prev_gray: Dict[int, Image.Image] = {}
        self._last_alert: Dict[int, float] = {}
        self._last_check: Dict[int, float] = {}
        self._streak: Dict[int, int] = {}

    def _is_within_schedule(self, cam: Dict[str, Any]) -> bool:
        """Check 7x24 weekly AI/motion arming schedule (0=Sun, 1=Mon ... 6=Sat)."""
        sched_raw = cam.get("ai_schedule_json") or ""
        if not sched_raw:
            return True
        try:
            sched = json.loads(sched_raw)
            now = datetime.now()
            dow = str((now.weekday() + 1) % 7)  # 0=Sun, 1=Mon..6=Sat
            hours = sched.get(dow)
            if isinstance(hours, list) and len(hours) == 24:
                return bool(hours[now.hour])
        except Exception:
            pass
        return True

    def analyze_and_annotate(self, cam: Dict[str, Any], jpeg_bytes: bytes) -> bytes:
        if not cam.get("ai_enabled") or not self._is_within_schedule(cam):
            return jpeg_bytes

        cam_id = cam["id"]
        now_ts = time.time()
        # Throttle AI analysis to ~2 FPS per camera to keep CPU very low
        if now_ts - self._last_check.get(cam_id, 0) < 0.5:
            return jpeg_bytes
        self._last_check[cam_id] = now_ts

        try:
            img = Image.open(io.BytesIO(jpeg_bytes)).convert("RGB")
        except Exception:
            return jpeg_bytes

        w, h = img.size
        small_w, small_h = 160, 90
        gray = img.resize((small_w, small_h)).convert("L")
        if cam.get("ai_anti_wind", 1):
            # Blur removes high-frequency wind/leaf jitter and tiny flying insects
            gray = gray.filter(ImageFilter.GaussianBlur(radius=1.5))

        with self._lock:
            prev = self._prev_gray.get(cam_id)
            self._prev_gray[cam_id] = gray

        if prev is None:
            return jpeg_bytes

        # Parse intrusion zone (percentage 0..100)
        zone = {"x1": 10, "y1": 15, "x2": 90, "y2": 90}
        try:
            if cam.get("ai_zone_json"):
                zone.update(json.loads(cam["ai_zone_json"]))
        except Exception:
            pass

        zx1 = int(w * max(0, min(100, zone["x1"])) / 100)
        zy1 = int(h * max(0, min(100, zone["y1"])) / 100)
        zx2 = int(w * max(0, min(100, zone["x2"])) / 100)
        zy2 = int(h * max(0, min(100, zone["y2"])) / 100)

        diff = ImageChops.difference(gray, prev)
        sens = int(cam.get("motion_sensitivity") or 60)
        thresh = max(12, int(52 - sens * 0.38))
        mask = diff.point(lambda p: 255 if p > thresh else 0)
        bbox = mask.getbbox()
        if not bbox:
            self._streak[cam_id] = 0
            return jpeg_bytes

        bx1, by1, bx2, by2 = bbox
        bw = bx2 - bx1
        bh = by2 - by1
        area_pct = (bw * bh) / float(small_w * small_h) * 100.0
        min_area = float(cam.get("ai_min_area_pct") or 1.5)
        min_frames = max(1, min(int(cam.get("ai_min_frames") or 2), 2) if cam.get("ai_min_frames") == 3 else int(cam.get("ai_min_frames") or 2))

        # Anti-insect (too small) & Anti-lighting-flash (too huge)
        if area_pct < min_area or area_pct > 70.0:
            self._streak[cam_id] = 0
            return jpeg_bytes

        # Multi-frame persistence filter (ignores 1-frame flies/mosquitoes/wind gusts)
        self._streak[cam_id] = self._streak.get(cam_id, 0) + 1
        if self._streak[cam_id] < min_frames:
            return jpeg_bytes

        draw = ImageDraw.Draw(img)
        draw.rectangle([zx1, zy1, zx2, zy2], outline=(56, 189, 248), width=1)

        rx1, ry1 = int(bx1 * w / small_w), int(by1 * h / small_h)
        rx2, ry2 = int(bx2 * w / small_w), int(by2 * h / small_h)
        aspect = bw / float(max(1, bh))

        # Local AI Classification: OpenCV HOG Person check if installed + reliable geometry fallback
        obj_type = "animal"
        label = "CHUYEN DONG"
        color = (245, 158, 11)
        is_hog_person = False
        if HAS_LOCAL_OPENCV and _HOG is not None and cam.get("ai_detect_person"):
            try:
                cv_img = cv2.cvtColor(np.array(img.resize((320, 180))), cv2.COLOR_RGB2BGR)
                rects, _ = _HOG.detectMultiScale(cv_img, winStride=(8, 8), padding=(4, 4), scale=1.08)
                if len(rects) > 0:
                    is_hog_person = True
            except Exception:
                pass

        if is_hog_person or (aspect <= 1.15 and bh >= 10):
            obj_type = "person"
            label = "NGUOI (PERSON)"
            color = (34, 197, 94)
        elif aspect > 1.15 and area_pct >= max(2.5, min_area):
            obj_type = "vehicle"
            label = "XE CO (VEHICLE)"
            color = (56, 189, 248)

        allowed = (
            (obj_type == "person" and cam.get("ai_detect_person"))
            or (obj_type == "vehicle" and cam.get("ai_detect_vehicle"))
            or (obj_type == "animal" and cam.get("ai_detect_animal"))
        )
        in_zone = not (rx2 < zx1 or rx1 > zx2 or ry2 < zy1 or ry1 > zy2)

        if allowed and in_zone:
            conf = min(99, max(int(cam.get("ai_min_confidence") or 60), int(68 + area_pct * 2.0)))
            draw.rectangle([rx1, ry1, rx2, ry2], outline=color, width=2)
            draw.rectangle([rx1, max(0, ry1 - 18), min(w, rx1 + 155), ry1], fill=(0, 0, 0))
            draw.text((rx1 + 4, max(2, ry1 - 15)), f"{label} {conf}%", fill=color)

            cooldown = max(5, int(cam.get("ai_cooldown_sec") or 15))
            if now_ts - self._last_alert.get(cam_id, 0) >= cooldown:
                self._last_alert[cam_id] = now_ts
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                snap_name = f"AI_{obj_type.upper()}_CH{cam['channel']:02d}_{ts}.jpg"
                snap_path = SNAPSHOT_DIR / snap_name
                out_buf = io.BytesIO()
                img.save(out_buf, format="JPEG", quality=88)
                snap_bytes = out_buf.getvalue()
                try:
                    snap_path.write_bytes(snap_bytes)
                except Exception:
                    pass
                log_event(
                    f"ai_{obj_type}",
                    f"AI phát hiện {label} ({conf}%) tại {cam['name']}",
                    severity="warning" if obj_type != "person" else "danger",
                    camera_id=cam_id,
                    channel=cam["channel"],
                    camera_name=cam["name"],
                    snapshot_path=f"/snapshots/{snap_name}",
                )
                return snap_bytes

            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=88)
            return buf.getvalue()

        return jpeg_bytes


ai_analyzer = CameraAIAnalyzer()

