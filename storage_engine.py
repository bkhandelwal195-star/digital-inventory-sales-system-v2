import contextlib
import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Tuple

try:
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover
    fcntl = None

DATA_DIR = Path(".data")
DATA_FILE = DATA_DIR / "shop_records.json"
LOCK_DIR = DATA_DIR / "locks"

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
def shop_lock(shop_id: str):
    key = normalize_shop_id(shop_id) or "global"
    tlock = _get_thread_lock(key)
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = LOCK_DIR / f"{key}.lock"
    with tlock:
        fh = open(lock_path, "a+", encoding="utf-8")
        try:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            if fcntl is not None:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            fh.close()


def load_all_data() -> Dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not DATA_FILE.exists():
        return {"shops": {}}
    try:
        raw = DATA_FILE.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("shops"), dict):
            return parsed
    except Exception:
        pass
    return {"shops": {}}


def save_all_data(data: Dict[str, Any]) -> Tuple[bool, str]:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, indent=2, ensure_ascii=False)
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
