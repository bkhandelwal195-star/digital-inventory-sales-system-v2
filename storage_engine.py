import json
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

try:
    import fcntl  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

DATA_DIR = Path(os.environ.get("SMARTSHOP_DATA_DIR", ".data"))
RECORDS_FILE = DATA_DIR / "shop_records.json"
ASSETS_DEMO_DIR = Path("assets/demo")
MAX_IMAGE_BYTES = 350_000

_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: Dict[str, threading.RLock] = {}


def _get_thread_lock(key: str) -> threading.RLock:
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _THREAD_LOCKS[key] = lock
        return lock


def normalize_shop_id(shop_id: str) -> str:
    if not isinstance(shop_id, str):
        return ""
    return "".join(
        ch for ch in shop_id.strip().lower() if ch.isalnum() or ch in ("_", "-")
    )


def safe_demo_asset_path(rel_path: str) -> Optional[Path]:
    if not isinstance(rel_path, str):
        return None
    cleaned = rel_path.strip()
    if not cleaned:
        return None
    if cleaned.lower().startswith("demo_asset:"):
        cleaned = cleaned.split(":", 1)[1].strip()
    cleaned = cleaned.lstrip("/\\")
    if not cleaned:
        return None

    try:
        base = ASSETS_DEMO_DIR.resolve()
        candidate = (base / cleaned).resolve()
    except OSError:
        return None

    if candidate == base or base not in candidate.parents:
        return None

    try:
        return candidate if candidate.is_file() else None
    except OSError:
        return None


@contextmanager
def shop_lock(shop_id: str) -> Iterator[None]:
    safe_id = normalize_shop_id(shop_id) or "default_shop"
    thread_lock = _get_thread_lock(safe_id)

    with thread_lock:
        lock_file = None
        locked_fd = False
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            lock_path = DATA_DIR / f".lock_{safe_id}"
            lock_file = open(lock_path, "a+", encoding="utf-8")
            if fcntl is not None:
                try:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                    locked_fd = True
                except OSError:
                    locked_fd = False
            yield
        except OSError:
            # Keep the app running even if the filesystem restricts lock files.
            yield
        finally:
            if lock_file is not None:
                if locked_fd and fcntl is not None:
                    try:
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                try:
                    lock_file.close()
                except OSError:
                    pass


def default_records() -> Dict[str, Any]:
    return {"schema_version": 2, "shops": {}}


def load_all_data() -> Dict[str, Any]:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not RECORDS_FILE.exists():
            return default_records()
        raw = RECORDS_FILE.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("shops"), dict):
            return default_records()
        if "schema_version" not in data:
            data["schema_version"] = 2
        return data
    except Exception:
        return default_records()


def save_all_data(data: Dict[str, Any]) -> Tuple[bool, str]:
    tmp_name: Optional[str] = None
    try:
        if not isinstance(data, dict):
            return False, "save_failed:invalid_payload"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, indent=2, ensure_ascii=False)
        fd, tmp_name = tempfile.mkstemp(
            prefix="records_", suffix=".tmp", dir=str(DATA_DIR)
        )
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(payload)
            tmp_file.flush()
            try:
                os.fsync(tmp_file.fileno())
            except OSError:
                pass
        os.replace(tmp_name, RECORDS_FILE)
        tmp_name = None
        return True, "saved"
    except Exception as exc:
        if tmp_name:
            try:
                if os.path.exists(tmp_name):
                    os.remove(tmp_name)
            except OSError:
                pass
        return False, f"save_failed:{exc}"
