import contextlib
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

try:
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover
    fcntl = None

DATA_DIR = Path(".data")
DATA_FILE = DATA_DIR / "shop_records.json"
LOCK_DIR = DATA_DIR / "locks"
ASSETS_DEMO_DIR = Path("assets") / "demo"
MAX_IMAGE_BYTES = 350_000

_THREAD_LOCKS: Dict[str, threading.RLock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def normalize_shop_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip().lower())
    return cleaned.strip("_")


def _get_thread_lock(key: str) -> threading.RLock:
    with _THREAD_LOCKS_GUARD:
        if key not in _THREAD_LOCKS:
            _THREAD_LOCKS[key] = threading.RLock()
        return _THREAD_LOCKS[key]


@contextlib.contextmanager
def shop_lock(shop_id: str, timeout_sec: float = 5.0):
    key = normalize_shop_id(shop_id) or "global"
    tlock = _get_thread_lock(key)
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = LOCK_DIR / f"{key}.lock"
    deadline = time.monotonic() + max(0.1, float(timeout_sec))
    with tlock:
        fh = open(lock_path, "a+", encoding="utf-8")
        locked = False
        try:
            if fcntl is not None:
                while True:
                    try:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                            locked = True
                            break
                        time.sleep(0.05)
            yield
        finally:
            if fcntl is not None and locked:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            fh.close()


def _normalize_store_root(parsed: Dict[str, Any]) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    users = parsed.get("users")
    shops = parsed.get("shops")
    if isinstance(users, dict):
        for k, v in users.items():
            if isinstance(v, dict):
                merged[str(k)] = dict(v)
    if isinstance(shops, dict):
        for k, v in shops.items():
            if isinstance(v, dict):
                base = dict(merged.get(str(k), {}))
                base.update(v)
                merged[str(k)] = base
    return {"shops": merged, "users": {k: dict(v) for k, v in merged.items()}}


def load_all_data() -> Dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not DATA_FILE.exists():
        return {"shops": {}, "users": {}}
    try:
        raw = DATA_FILE.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return _normalize_store_root(parsed)
    except Exception:
        pass
    return {"shops": {}, "users": {}}


def save_all_data(data: Dict[str, Any]) -> Tuple[bool, str]:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        normalized = _normalize_store_root(data if isinstance(data, dict) else {})
        payload = json.dumps(normalized, indent=2, ensure_ascii=False)
        fd, tmp_name = tempfile.mkstemp(prefix="shops_", suffix=".json", dir=str(DATA_DIR))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, DATA_FILE)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.remove(tmp_name)
                except OSError:
                    pass
        return True, "Saved"
    except Exception as exc:
        return False, f"Save failed: {exc}"


def resolve_demo_asset_path(rel_ref: str) -> Optional[Path]:
    if not rel_ref:
        return None
    clean = str(rel_ref).strip()
    if clean.startswith("demo_asset:"):
        clean = clean[len("demo_asset:") :].strip()
    clean = clean.lstrip("/\\")
    if not clean:
        return None
    base = ASSETS_DEMO_DIR.resolve()
    candidate = (base / clean).resolve()
    if base not in candidate.parents:
        return None
    if not candidate.is_file():
        return None
    try:
        if candidate.stat().st_size > MAX_IMAGE_BYTES:
            return None
    except OSError:
        return None
    return candidate
