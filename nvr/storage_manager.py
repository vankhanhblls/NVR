import json
import os
import platform
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

from .database import DEFAULT_STORAGE_DIR, get_db, log_event


def _human_size(num_bytes: int) -> str:
    if num_bytes is None or num_bytes < 0:
        return "0 B"
    for unit in ["B", "KB", "MB", "GB", "TB", "PB"]:
        if num_bytes < 1024.0:
            return f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f} EB"


def _is_writable(path: str) -> bool:
    try:
        if not path or not os.path.exists(path):
            return False
        test_file = os.path.join(path, ".nvr_write_test")
        with open(test_file, "w") as f:
            f.write("ok")
        os.remove(test_file)
        return True
    except Exception:
        return os.access(path, os.W_OK)


def _get_linux_lsblk_disks() -> List[Dict[str, Any]]:
    """Query Linux block devices using lsblk for detailed HDD/SSD/NVMe info."""
    disks: List[Dict[str, Any]] = []
    try:
        cmd = [
            "lsblk",
            "-J",
            "-b",
            "-o",
            "NAME,KNAME,PATH,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL,SERIAL,RM,ROTA,TRAN",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        if res.returncode != 0:
            return []
        data = json.loads(res.stdout)
        blockdevices = data.get("blockdevices", [])

        def flatten(dev: Dict[str, Any], parent_model: str = "", parent_tran: str = "", parent_rota: Any = None):
            dtype = dev.get("type", "")
            name = dev.get("name", "")
            if dtype in ("loop", "rom"):
                return
            model = (dev.get("model") or parent_model or "").strip()
            tran = (dev.get("tran") or parent_tran or "").strip()
            rota = dev.get("rota") if dev.get("rota") is not None else parent_rota
            disk_kind = "NVMe" if "nvme" in name else ("HDD" if str(rota) in ("1", "True", "true") else "SSD")
            size_bytes = int(dev.get("size") or 0)
            mountpoint = dev.get("mountpoint") or ""
            fstype = dev.get("fstype") or ""

            used_bytes = 0
            free_bytes = 0
            percent = 0.0
            writable = False
            if mountpoint and os.path.exists(mountpoint):
                try:
                    usage = psutil.disk_usage(mountpoint)
                    size_bytes = usage.total
                    used_bytes = usage.used
                    free_bytes = usage.free
                    percent = usage.percent
                    writable = os.access(mountpoint, os.W_OK)
                except Exception:
                    pass

            children = dev.get("children") or []
            if dtype in ("part", "lvm", "raid0", "raid1", "raid5", "raid10", "crypt") or (dtype == "disk" and not children):
                disks.append(
                    {
                        "device": dev.get("path") or f"/dev/{name}",
                        "name": name,
                        "model": model or f"Linux {disk_kind} ({tran.upper() or 'BLOCK'})",
                        "disk_type": disk_kind,
                        "transport": tran.upper() if tran else "SATA/LOCAL",
                        "fstype": fstype or "unformatted",
                        "mountpoint": mountpoint,
                        "mounted": bool(mountpoint),
                        "total_bytes": size_bytes,
                        "used_bytes": used_bytes,
                        "free_bytes": free_bytes,
                        "total_human": _human_size(size_bytes),
                        "used_human": _human_size(used_bytes),
                        "free_human": _human_size(free_bytes),
                        "percent": round(percent, 1),
                        "writable": writable,
                        "removable": bool(dev.get("rm")),
                        "os": "linux",
                    }
                )
            for child in children:
                flatten(child, model, tran, rota)

        for d in blockdevices:
            flatten(d)
    except Exception:
        return []
    return disks


def list_system_disks() -> Dict[str, Any]:
    """List all hard drives / partitions. Uses lsblk on Linux and psutil fallback everywhere."""
    sys_os = platform.system().lower()
    disks: List[Dict[str, Any]] = []

    if sys_os == "linux":
        disks = _get_linux_lsblk_disks()

    # Fallback or supplement with psutil.disk_partitions
    if not disks:
        seen_mounts = set()
        for part in psutil.disk_partitions(all=False):
            if part.mountpoint in seen_mounts:
                continue
            if sys_os == "linux" and (
                part.device.startswith("/dev/loop")
                or part.fstype in ("squashfs", "tmpfs", "devtmpfs", "overlay", "proc", "sysfs")
            ):
                continue
            seen_mounts.add(part.mountpoint)
            try:
                usage = psutil.disk_usage(part.mountpoint)
                disks.append(
                    {
                        "device": part.device,
                        "name": os.path.basename(part.device) or part.device,
                        "model": f"{platform.system()} Drive ({part.fstype or 'NTFS/FS'})",
                        "disk_type": "HDD/SSD",
                        "transport": "LOCAL",
                        "fstype": part.fstype or "unknown",
                        "mountpoint": part.mountpoint,
                        "mounted": True,
                        "total_bytes": usage.total,
                        "used_bytes": usage.used,
                        "free_bytes": usage.free,
                        "total_human": _human_size(usage.total),
                        "used_human": _human_size(usage.used),
                        "free_human": _human_size(usage.free),
                        "percent": round(usage.percent, 1),
                        "writable": os.access(part.mountpoint, os.W_OK),
                        "removable": "removable" in part.opts.lower(),
                        "os": sys_os,
                    }
                )
            except Exception:
                continue

    return {
        "os": platform.system(),
        "hostname": platform.node(),
        "disks": disks,
    }


def browse_directory(path: Optional[str] = None) -> Dict[str, Any]:
    """Browse directories on the server filesystem so the user can pick/create NVR storage folders."""
    if not path:
        path = "/" if platform.system().lower() == "linux" else str(Path.cwd().anchor or "C:\\")

    p = Path(path)
    if not p.exists() or not p.is_dir():
        raise ValueError(f"Thư mục không tồn tại: {path}")

    entries = []
    try:
        for item in sorted(p.iterdir(), key=lambda x: x.name.lower()):
            if item.is_dir():
                try:
                    writable = os.access(str(item), os.W_OK)
                except Exception:
                    writable = False
                entries.append(
                    {
                        "name": item.name,
                        "path": str(item),
                        "writable": writable,
                    }
                )
    except PermissionError:
        raise PermissionError(f"Không có quyền truy cập thư mục: {path}")

    parent = str(p.parent) if p.parent != p else None
    return {
        "current_path": str(p),
        "parent_path": parent,
        "writable": os.access(str(p), os.W_OK),
        "directories": entries,
    }


def create_storage_directory(base_path: str, folder_name: str) -> Dict[str, Any]:
    """Create a new storage directory on a mounted drive and verify write permissions."""
    if not base_path or "\x00" in base_path or "\x00" in folder_name:
        raise ValueError("Đường dẫn không hợp lệ")
    clean_name = folder_name.strip().strip("/\\")
    if not clean_name or ".." in clean_name or "/" in clean_name or "\\" in clean_name:
        raise ValueError("Tên thư mục không hợp lệ (không chứa ký tự đường dẫn)")

    base_resolved = str(Path(base_path).resolve()).lower()
    blocked_prefixes = ("/etc", "/proc", "/sys", "/dev", "/boot", "c:\\windows", "c:\\program files")
    if any(base_resolved == b or base_resolved.startswith(b + os.sep) for b in blocked_prefixes):
        raise PermissionError("Không được phép tạo thư mục lưu trữ trong thư mục hệ thống")

    target = Path(base_path).resolve() / clean_name
    target.mkdir(parents=True, exist_ok=True)

    # Create standard NVR subfolders
    (target / "snapshots").mkdir(exist_ok=True)
    if not _is_writable(str(target)):
        raise PermissionError(f"Thư mục {target} không có quyền ghi (Read-Only)")

    usage = psutil.disk_usage(str(target))
    log_event("storage", f"Đã tạo thư mục lưu trữ mới: {target}", severity="info")
    return {
        "path": str(target),
        "writable": True,
        "total_human": _human_size(usage.total),
        "free_human": _human_size(usage.free),
        "percent": round(usage.percent, 1),
    }


def get_storage_pools() -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM storage_pools ORDER BY priority ASC, id ASC").fetchall()

    pools = []
    for r in rows:
        item = dict(r)
        p = Path(item["path"])
        exists = p.exists()
        item["exists"] = exists
        if exists:
            try:
                usage = psutil.disk_usage(str(p))
                item["total_bytes"] = usage.total
                item["used_bytes"] = usage.used
                item["free_bytes"] = usage.free
                item["total_human"] = _human_size(usage.total)
                item["used_human"] = _human_size(usage.used)
                item["free_human"] = _human_size(usage.free)
                item["percent"] = round(usage.percent, 1)
                item["writable"] = os.access(str(p), os.W_OK)
            except Exception:
                item["total_human"] = "N/A"
                item["free_human"] = "N/A"
                item["percent"] = 0
                item["writable"] = False
        else:
            item["total_human"] = "Offline"
            item["free_human"] = "0 B"
            item["percent"] = 0
            item["writable"] = False
        pools.append(item)
    return pools


def get_active_storage_path() -> Path:
    """Return the highest-priority active & writable storage pool path."""
    pools = get_storage_pools()
    for p in pools:
        if p["is_active"] and p["exists"] and p["writable"]:
            if p["percent"] < p["max_usage_percent"] or p["overwrite_policy"] == "overwrite":
                return Path(p["path"])
    DEFAULT_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    return DEFAULT_STORAGE_DIR


def enforce_storage_retention():
    """FIFO Auto-Overwrite: delete oldest recordings when active pool exceeds max_usage_percent."""
    pools = get_storage_pools()
    for pool in pools:
        if not (pool["is_active"] and pool["exists"] and pool["overwrite_policy"] == "overwrite"):
            continue
        if pool["percent"] < pool["max_usage_percent"]:
            continue

        # Delete oldest 5 recordings from DB and disk
        with get_db() as conn:
            old_recs = conn.execute(
                "SELECT id, file_path FROM recordings WHERE file_path LIKE ? ORDER BY start_time ASC LIMIT 5",
                (f"{pool['path']}%",),
            ).fetchall()
            deleted_count = 0
            for rec in old_recs:
                try:
                    if os.path.exists(rec["file_path"]):
                        os.remove(rec["file_path"])
                    conn.execute("DELETE FROM recordings WHERE id = ?", (rec["id"],))
                    deleted_count += 1
                except Exception:
                    pass
            if deleted_count > 0:
                log_event(
                    "storage_overwrite",
                    f"Ổ lưu trữ {pool['name']} đạt {pool['percent']}% - Đã tự động ghi đè xóa {deleted_count} tệp cũ nhất",
                    severity="warning",
                )
