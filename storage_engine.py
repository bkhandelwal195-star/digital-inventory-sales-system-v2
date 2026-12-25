import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

_BASE_DIR = Path(__file__).resolve().parent
_DATA_FILE = Path(os.environ.get("SMARTSHOP_DATA_FILE", _BASE_DIR / "smartshop_data.json"))
_LOCKS_GUARD = threading.Lock()
_SHOP_LOCKS: Dict[str, threading.RLock] = {}


def _default_store() -> Dict[str, Any]:
    return {"shops": {}, "users": {}}


def load_all_data() -> Dict[str, Any]:
    if not _DATA_FILE.is_file():
        return _default_store()
    try:
        raw = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    except Exception:
        return _default_store()
    if not isinstance(raw, dict):
        return _default_store()
    raw.setdefault("shops", {})
    raw.setdefault("users", {})
    return raw


def save_all_data(data: Dict[str, Any]) -> Tuple[bool, str]:
    try:
        _DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = _DATA_FILE.with_suffix(".tmp")
        payload = json.dumps(data, indent=2, ensure_ascii=False)
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, _DATA_FILE)
        return True, "Saved."
    except Exception as exc:
        return False, f"Failed to save data: {exc}"


@contextmanager
def shop_lock(shop_id: str) -> Iterator[None]:
    key = (shop_id or "default").strip().lower()
    with _LOCKS_GUARD:
        lock = _SHOP_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _SHOP_LOCKS[key] = lock
    lock.acquire()
    try:
        yield
    finally:
        lock.release()


def resolve_demo_asset_path(asset_ref: str) -> Optional[Path]:
    if not asset_ref:
        return None
    candidate = Path(asset_ref)
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None
    assets_path = _BASE_DIR / "assets" / candidate
    if assets_path.is_file():
        return assets_path
    direct_path = _BASE_DIR / candidate
    return direct_path if direct_path.is_file() else None
