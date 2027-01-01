import json
import math
import os
import shutil
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple


_BASE_DIR = Path(__file__).resolve().parent
_DATA_FILE = Path(os.environ.get("SMARTSHOP_DATA_FILE", str(_BASE_DIR / "smartshop_data.json")))
_BACKUP_FILE = _DATA_FILE.with_name(_DATA_FILE.name + ".bak")

_LOCKS_GUARD = threading.Lock()
_SAVE_LOCK = threading.RLock()
_SHOP_LOCKS: Dict[str, threading.RLock] = {}


def _cloud_config():
    """Return server-side Supabase credentials, if configured."""
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    try:
        import streamlit as st
        url = url or str(st.secrets.get("SUPABASE_URL", "")).strip()
        key = key or str(st.secrets.get("SUPABASE_SERVICE_ROLE_KEY", "")).strip()
    except Exception:
        pass
    return url, key


def cloud_storage_enabled() -> bool:
    # Treat a partially entered cloud configuration as cloud mode so the app
    # reports a setup error instead of silently writing to a separate local file.
    url, key = _cloud_config()
    return bool(url or key)


def storage_status() -> str:
    if cloud_storage_enabled():
        return "Supabase PostgreSQL JSONB mode (cloud connection is checked on each operation)"
    return "Local JSON demo mode (hosted local files may not persist across restarts or redeployments)"


def storage_warning() -> str:
    return ""


def _supabase_client():
    url, key = _cloud_config()
    if not (url and key):
        raise RuntimeError(
            "Supabase setup is incomplete. Configure both SUPABASE_URL and "
            "SUPABASE_SERVICE_ROLE_KEY, or remove both to use local JSON demo mode."
        )
    try:
        from supabase import create_client
    except ImportError as exc:
        raise RuntimeError("Supabase library is missing. Install requirements.txt and redeploy.") from exc
    return create_client(url, key)


def _default_store() -> Dict[str, Any]:
    return {"shops": {}, "users": {}}


def _read_json_file(path: Path) -> Optional[Dict[str, Any]]:
    try:
        if not path.is_file():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        shops = raw.get("shops", {})
        users = raw.get("users", {})
        if not isinstance(shops, dict) or not isinstance(users, dict):
            return None
        raw["shops"] = shops
        raw["users"] = users
        return raw
    except (OSError, ValueError, TypeError):
        return None


def _valid_store(payload: Any) -> bool:
    return (
        isinstance(payload, dict)
        and isinstance(payload.get("shops", {}), dict)
        and isinstance(payload.get("users", {}), dict)
    )


def load_all_data() -> Dict[str, Any]:
    """Load from Supabase when configured; never silently switch storage backends."""
    with _SAVE_LOCK:
        if cloud_storage_enabled():
            client = _supabase_client()  # raises clearly for partial/broken setup
            result = (
                client.table("smartshop_state")
                .select("data,revision")
                .eq("id", 1)
                .limit(1)
                .execute()
            )
            rows = getattr(result, "data", None) or []
            if not rows:
                payload = _default_store()
                payload["_storage_revision"] = 0
                return payload
            payload = rows[0].get("data")
            if not _valid_store(payload):
                raise RuntimeError("Cloud database contains an invalid SmartShop data record.")
            payload.setdefault("shops", {})
            payload.setdefault("users", {})
            payload["_storage_revision"] = int(rows[0].get("revision") or 0)
            return payload

        main_data = _read_json_file(_DATA_FILE)
        if main_data is not None:
            main_data["_storage_revision"] = 0
            return main_data
        backup_data = _read_json_file(_BACKUP_FILE)
        if backup_data is not None:
            backup_data["_storage_revision"] = 0
            return backup_data
        if _DATA_FILE.exists():
            raise RuntimeError(
                "The local JSON data file is damaged and no valid backup exists. "
                "Saving is blocked to protect the existing data. Restore a verified backup."
            )
        payload = _default_store()
        payload["_storage_revision"] = 0
        return payload

def save_all_data(data: Dict[str, Any]) -> Tuple[bool, str]:
    """Save local JSON atomically or cloud JSON with optimistic revision checking."""
    if not _valid_store(data):
        return False, "Invalid shops or users data."

    payload = {key: value for key, value in data.items() if key != "_storage_revision"}
    if cloud_storage_enabled():
        try:
            expected = int(data.get("_storage_revision", 0))
            client = _supabase_client()
            result = client.rpc(
                "smartshop_save_state",
                {"p_data": payload, "p_expected_revision": expected},
            ).execute()
            response = getattr(result, "data", None)
            if isinstance(response, list) and response:
                response = response[0]
            if not isinstance(response, dict):
                return False, "Cloud save returned an unexpected response. No success was assumed."
            if not response.get("saved"):
                current = response.get("current_revision", "unknown")
                return False, (
                    "Another user saved newer shop data. Your outdated update was stopped to protect inventory. "
                    f"Latest revision: {current}. Refresh and try the operation again."
                )
            data["_storage_revision"] = int(response.get("revision", expected + 1))
            return True, "Saved to Supabase cloud database."
        except Exception as exc:
            return False, f"Supabase save failed; no local fallback was used: {exc}"

    temp_data_path = None
    temp_backup_path = None
    try:
        serialized = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False)
        with _SAVE_LOCK:
            _DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
            main_exists = _DATA_FILE.exists()
            main_valid = _read_json_file(_DATA_FILE) is not None
            backup_valid = _read_json_file(_BACKUP_FILE) is not None
            if main_exists and not main_valid and not backup_valid:
                return False, "Existing data is damaged and no valid backup exists. Saving was stopped to protect your data."
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=str(_DATA_FILE.parent),
                prefix=_DATA_FILE.name + ".", suffix=".tmp", delete=False,
            ) as temp_file:
                temp_data_path = Path(temp_file.name)
                temp_file.write(serialized)
                temp_file.flush()
                os.fsync(temp_file.fileno())
            if main_valid:
                with tempfile.NamedTemporaryFile(
                    dir=str(_BACKUP_FILE.parent), prefix=_BACKUP_FILE.name + ".",
                    suffix=".tmp", delete=False,
                ) as backup_file:
                    temp_backup_path = Path(backup_file.name)
                shutil.copy2(_DATA_FILE, temp_backup_path)
                os.replace(temp_backup_path, _BACKUP_FILE)
                temp_backup_path = None
            os.replace(temp_data_path, _DATA_FILE)
            temp_data_path = None
        return True, "Saved successfully to local JSON."
    except (OSError, TypeError, ValueError) as exc:
        return False, f"Failed to save data: {exc}"
    finally:
        for path in (temp_data_path, temp_backup_path):
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass


def commit_sale(shop_id: str, bill: Dict[str, Any]) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """Commit stock deduction and bill insertion atomically in cloud mode."""
    if not isinstance(bill, dict) or not isinstance(bill.get("items"), list) or not bill["items"]:
        return False, "A bill must contain at least one item.", None
    if cloud_storage_enabled():
        try:
            result = _supabase_client().rpc(
                "smartshop_commit_sale", {"p_shop_id": str(shop_id), "p_bill": bill}
            ).execute()
            response = getattr(result, "data", None)
            if isinstance(response, list) and response:
                response = response[0]
            if not isinstance(response, dict) or not response.get("saved"):
                message = response.get("message", "Sale was not committed.") if isinstance(response, dict) else "Unexpected cloud response."
                return False, str(message), None
            return True, "Bill and stock update saved atomically to cloud.", response.get("bill") or bill
        except Exception as exc:
            # A timed-out RPC may have committed in PostgreSQL even if its reply was lost.
            # Never replay that sale against a separate local copy; ask the owner to verify bills.
            return False, (
                "Cloud sale status could not be confirmed. Do not retry immediately; "
                "refresh the bill list and verify whether the bill was recorded. Details: " + str(exc)
            ), None

    with shop_lock(shop_id):
        data = load_all_data()
        shop = data.get("shops", {}).get(shop_id) or data.get("users", {}).get(shop_id)
        if not isinstance(shop, dict):
            return False, "Shop record was not found.", None
        products = shop.setdefault("products", [])
        bill_id = str(bill.get("bill_id", "")).strip()
        if not bill_id:
            return False, "Bill ID is required.", None
        existing_bill = next((b for b in shop.setdefault("bills", []) if str(b.get("bill_id", "")) == bill_id), None)
        if existing_bill is not None:
            return True, "Bill was already recorded; no duplicate stock deduction was made.", existing_bill
        quantities: Dict[str, int] = {}
        calculated_total = 0.0
        for item in bill["items"]:
            if not isinstance(item, dict):
                return False, "Invalid bill item.", None
            pid = str(item.get("id", "")).strip()
            raw_qty = item.get("qty", 0)
            if isinstance(raw_qty, bool) or not str(raw_qty).strip().isdigit():
                return False, "Invalid product quantity in bill.", None
            qty = int(raw_qty)
            try:
                line_price = float(item.get("sell_price", 0))
            except (TypeError, ValueError, OverflowError):
                return False, "Invalid selling price in bill.", None
            if not pid or qty <= 0 or not math.isfinite(line_price) or line_price < 0:
                return False, "Invalid product, quantity or selling price in bill.", None
            calculated_total += line_price * qty
            quantities[pid] = quantities.get(pid, 0) + qty
        try:
            supplied_total = float(bill.get("total", calculated_total))
        except (TypeError, ValueError, OverflowError):
            return False, "Invalid bill total.", None
        if not math.isfinite(supplied_total) or abs(supplied_total - calculated_total) > 0.02:
            return False, "Bill total does not match its item quantities and prices. Refresh the cart.", None
        by_id = {str(p.get("id")): p for p in products}
        profit = 0.0
        profit_cost_review = False
        for pid, qty in quantities.items():
            product = by_id.get(pid)
            if product is None:
                return False, f"Product {pid} was not found. Refresh inventory and try again.", None
            try:
                stock_now = int(product.get("stock", 0))
                current_price = float(product.get("sell_price", 0))
                buy_price = float(product.get("buy_price", 0))
            except (TypeError, ValueError, OverflowError):
                return False, f"Product {pid} has invalid stock or price data.", None
            if stock_now < qty:
                return False, f"Insufficient stock for product {pid}. Available: {stock_now}, requested: {qty}.", None
            if not all(math.isfinite(v) and v >= 0 for v in (current_price, buy_price)):
                return False, f"Product {pid} has invalid stock or price data.", None
            for line in bill["items"]:
                if str(line.get("id")) == pid:
                    try:
                        line_price = float(line.get("sell_price", 0))
                    except (TypeError, ValueError, OverflowError):
                        return False, "Invalid selling price in bill.", None
                    if not math.isfinite(line_price) or abs(line_price - current_price) > 0.0001:
                        return False, f"Selling price for {product.get('name', pid)} changed. Refresh the cart and try again.", None
            if product.get("needs_cost_review") or (current_price > 0 and buy_price <= 0):
                profit_cost_review = True
            else:
                profit += (current_price - buy_price) * qty
        for pid, qty in quantities.items():
            product = by_id[pid]
            product["stock"] = int(product.get("stock", 0)) - qty
            product["sold_qty"] = int(product.get("sold_qty", 0)) + qty
        saved_bill = dict(bill)
        saved_bill["profit"] = round(profit, 2)
        saved_bill["profit_cost_review"] = bool(profit_cost_review)
        shop.setdefault("bills", []).append(saved_bill)
        data.setdefault("shops", {})[shop_id] = shop
        data.setdefault("users", {})[shop_id] = shop
        ok, message = save_all_data(data)
        return ok, message, saved_bill if ok else None


@contextmanager
def shop_lock(shop_id: str) -> Iterator[None]:
    key = str(shop_id or "default").strip().lower()
    with _LOCKS_GUARD:
        lock = _SHOP_LOCKS.setdefault(key, threading.RLock())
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
