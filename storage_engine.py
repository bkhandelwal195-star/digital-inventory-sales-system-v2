
import json
import os
import shutil
import tempfile
import threading
import warnings
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple


_BASE_DIR = Path(__file__).resolve().parent
_DATA_FILE = Path(
    os.environ.get(
        "SMARTSHOP_DATA_FILE",
        str(_BASE_DIR / "smartshop_data.json"),
    )
)
_BACKUP_FILE = _DATA_FILE.with_name(_DATA_FILE.name + ".bak")

_LOCKS_GUARD = threading.Lock()
_SAVE_LOCK = threading.RLock()
_SHOP_LOCKS: Dict[str, threading.RLock] = {}


def _default_store() -> Dict[str, Any]:
    return {"shops": {}, "users": {}}


def _read_json_file(path: Path) -> Optional[Dict[str, Any]]:
    try:
        if not path.is_file():
            return None

        raw = json.loads(path.read_text(encoding="utf-8"))

        if not isinstance(raw, dict):
            return None

        raw.setdefault("shops", {})
        raw.setdefault("users", {})

        if not isinstance(raw["shops"], dict):
            return None

        if not isinstance(raw["users"], dict):
            return None

        return raw

    except (OSError, ValueError, TypeError):
        return None


def load_all_data() -> Dict[str, Any]:
    with _SAVE_LOCK:
        data = _read_json_file(_DATA_FILE)

        if data is not None:
            return data

        backup_data = _read_json_file(_BACKUP_FILE)

        if backup_data is not None:
            warnings.warn(
                "Main data file could not be read. "
                "Loaded the available backup instead.",
                RuntimeWarning,
            )
            return backup_data

        if _DATA_FILE.exists():
            warnings.warn(
                "Data file could not be read and no valid backup "
                "was found. Starting with an empty data store.",
                RuntimeWarning,
            )

        return _default_store()


def save_all_data(data: Dict[str, Any]) -> Tuple[bool, str]:
    if not isinstance(data, dict):
        return False, "Invalid data format."

    if not isinstance(data.get("shops", {}), dict):
        return False, "Invalid shops data."

    if not isinstance(data.get("users", {}), dict):
        return False, "Invalid users data."

    temp_path = None

    try:
        payload = json.dumps(
            data,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )

        with _SAVE_LOCK:
            _DATA_FILE.parent.mkdir(parents=True, exist_ok=True)

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(_DATA_FILE.parent),
                prefix=_DATA_FILE.name + ".",
                suffix=".tmp",
                delete=False,
            ) as temp_file:
                temp_path = Path(temp_file.name)
                temp_file.write(payload)
                temp_file.flush()
                os.fsync(temp_file.fileno())

            # Preserve the previous valid file as a backup.
            if _DATA_FILE.is_file():
                try:
                    shutil.copy2(_DATA_FILE, _BACKUP_FILE)
                except OSError:
                    warnings.warn(
                        "Could not create a data backup.",
                        RuntimeWarning,
                    )

            os.replace(temp_path, _DATA_FILE)
            temp_path = None

        return True, "Saved successfully."

    except (OSError, TypeError, ValueError) as exc:
        return False, f"Failed to save data: {exc}"

    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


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
