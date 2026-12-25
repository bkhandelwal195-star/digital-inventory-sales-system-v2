import hashlib
import re
from typing import Any, Dict, List, Optional, Tuple


def hash_secret(secret: str) -> str:
    return hashlib.sha256((secret or "").encode("utf-8")).hexdigest()


def normalize_shop_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip().lower())
    return cleaned.strip("_")


def normalize_worker_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip().lower())
    return cleaned.strip("_")


def default_products() -> List[Dict[str, Any]]:
    return [
        {
            "id": "P101",
            "brand": "Fortune",
            "name": "Sunlite Oil 1L",
            "category": "Grocery",
            "buy_price": 115.0,
            "sell_price": 135.0,
            "stock": 18,
            "min_limit": 5,
            "unit": "pack",
            "expiry": "2027-06-30",
            "sold_qty": 0,
            "needs_cost_review": False,
            "demo_asset": "products/p101_fortune_oil.jpg",
        },
        {
            "id": "P102",
            "brand": "Surf Excel",
            "name": "Matic Liquid 1L",
            "category": "Home Care",
            "buy_price": 180.0,
            "sell_price": 215.0,
            "stock": 8,
            "min_limit": 5,
            "unit": "bottle",
            "expiry": "2027-04-15",
            "sold_qty": 0,
            "needs_cost_review": False,
            "demo_asset": "products/p102_surf_excel.jpg",
        },
        {
            "id": "P103",
            "brand": "Britannia",
            "name": "Good Day Cookies",
            "category": "Snacks",
            "buy_price": 25.0,
            "sell_price": 35.0,
            "stock": 4,
            "min_limit": 5,
            "unit": "pack",
            "expiry": "2027-01-10",
            "sold_qty": 0,
            "needs_cost_review": False,
            "demo_asset": "products/p103_good_day.jpg",
        },
    ]


def ensure_demo_shop(data: Dict[str, Any]) -> Dict[str, Any]:
    store = data.setdefault("shops", {})
    users = data.setdefault("users", {})
    demo = store.get("demo_shop") or users.get("demo_shop")

    if not isinstance(demo, dict):
        demo = {
            "shop_id": "demo_shop",
            "shop_name": "Chandralekha General Store",
            "contact": "demo@smartshop.local",
            "owner_password": hash_secret("owner123"),
            "user_password": hash_secret("demo123"),
            "password": hash_secret("demo123"),
            "workers": {
                "worker_1": {
                    "label": "Counter Staff 1",
                    "pin_hash": hash_secret("demo123"),
                    "active": True,
                }
            },
            "products": default_products(),
            "bills": [],
            "holds": [],
            "returns": [],
            "promos": [],
            "is_demo": True,
        }
    else:
        demo.setdefault("shop_id", "demo_shop")
        demo.setdefault("shop_name", "Chandralekha General Store")
        demo.setdefault("contact", "demo@smartshop.local")
        if not demo.get("owner_password"):
            demo["owner_password"] = hash_secret("owner123")
        if not demo.get("user_password"):
            demo["user_password"] = demo.get("password") or hash_secret("demo123")
        if not isinstance(demo.get("workers"), dict) or not demo["workers"]:
            demo["workers"] = {
                "worker_1": {
                    "label": "Counter Staff 1",
                    "pin_hash": demo["user_password"],
                    "active": True,
                }
            }
        if not isinstance(demo.get("products"), list) or not demo["products"]:
            demo["products"] = default_products()
        demo.setdefault("bills", [])
        demo.setdefault("holds", [])
        demo.setdefault("returns", [])
        demo.setdefault("promos", [])
        demo.setdefault("is_demo", True)

    store["demo_shop"] = demo
    users["demo_shop"] = demo
    return data


def reset_demo_shop_data(data: Dict[str, Any]) -> Dict[str, Any]:
    store = data.setdefault("shops", {})
    users = data.setdefault("users", {})
    existing = store.get("demo_shop") or users.get("demo_shop") or {}
    fresh = {
        "shop_id": "demo_shop",
        "shop_name": existing.get("shop_name") or "Chandralekha General Store",
        "contact": existing.get("contact") or "demo@smartshop.local",
        "owner_password": existing.get("owner_password") or hash_secret("owner123"),
        "user_password": existing.get("user_password") or hash_secret("demo123"),
        "password": existing.get("password") or hash_secret("demo123"),
        "workers": existing.get("workers")
        or {
            "worker_1": {
                "label": "Counter Staff 1",
                "pin_hash": hash_secret("demo123"),
                "active": True,
            }
        },
        "products": default_products(),
        "bills": [],
        "holds": [],
        "returns": [],
        "promos": [],
        "is_demo": True,
    }
    store["demo_shop"] = fresh
    users["demo_shop"] = fresh
    return data


def authenticate_shop_session(
    data: Dict[str, Any],
    shop_id_raw: str,
    role: str,
    secret: str,
    worker_id_raw: str = "",
) -> Tuple[bool, str, Optional[str], Optional[str]]:
    shop_id = normalize_shop_id(shop_id_raw)
    if not shop_id:
        return False, "Enter a valid Shop / User ID.", None, None

    store = data.get("shops") or {}
    users = data.get("users") or {}
    shop = store.get(shop_id) or users.get(shop_id)
    if not isinstance(shop, dict):
        return False, "Shop account not found.", None, None

    digest = hash_secret(secret)
    role_norm = "owner" if role == "owner" else "user"

    if role_norm == "owner":
        stored_owner = shop.get("owner_password")
        if stored_owner:
            ok = digest == stored_owner
        else:
            ok = digest == shop.get("password")
        if not ok:
            return False, "Invalid Owner password.", None, None
        return True, "Signed in as Owner.", shop_id, "owner"

    worker_id = normalize_worker_id(worker_id_raw) or "worker_1"
    workers = shop.get("workers") if isinstance(shop.get("workers"), dict) else {}
    worker_rec = workers.get(worker_id)

    if isinstance(worker_rec, dict):
        if not worker_rec.get("active", True):
            return False, "This worker ID is disabled.", None, None
        if digest != worker_rec.get("pin_hash"):
            return False, "Invalid Worker ID or PIN.", None, None
        return True, f"Signed in as {worker_id}.", shop_id, worker_id

    stored_user = shop.get("user_password") or shop.get("password")
    if stored_user and digest == stored_user:
        return True, f"Signed in as {worker_id}.", shop_id, worker_id

    return False, "Invalid Worker ID or password.", None, None
