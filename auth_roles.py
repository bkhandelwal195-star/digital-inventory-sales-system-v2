
import hashlib
import hmac
import re
import secrets
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple


_HASH_PREFIX = "pbkdf2_sha256"
_PBKDF2_ITERATIONS = 310000


def normalize_shop_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", (raw or "").strip().lower())
    return cleaned.strip("_")


def normalize_worker_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", (raw or "").strip().lower())
    return cleaned.strip("_") or "worker_1"


def hash_secret(secret: str) -> str:
    value = str(secret or "")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        value.encode("utf-8"),
        salt,
        _PBKDF2_ITERATIONS,
    )
    return f"{_HASH_PREFIX}${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def _verify_secret(plain: str, stored: str) -> bool:
    value = str(plain or "")
    saved = str(stored or "")

    if not saved:
        return False

    if saved.startswith(_HASH_PREFIX + "$"):
        try:
            parts = saved.split("$")
            if len(parts) != 4:
                return False

            iterations = int(parts[1])
            salt = bytes.fromhex(parts[2])
            expected = bytes.fromhex(parts[3])

            if iterations <= 0 or not salt or not expected:
                return False

            actual = hashlib.pbkdf2_hmac(
                "sha256",
                value.encode("utf-8"),
                salt,
                iterations,
            )
            return hmac.compare_digest(actual, expected)

        except (ValueError, TypeError):
            return False

    # Support passwords saved by the older version.
    if re.fullmatch(r"[0-9a-fA-F]{64}", saved):
        old_hash = hashlib.sha256(value.encode("utf-8")).hexdigest()
        return hmac.compare_digest(old_hash.lower(), saved.lower())

    # Support older plain-text records.
    return hmac.compare_digest(value, saved)


def _seed_demo_products() -> List[Dict[str, Any]]:
    today = date.today()

    return [
        {
            "id": "P101",
            "brand": "Fortune",
            "name": "Sunlite Oil 1L",
            "category": "Grocery",
            "buy_price": 110.0,
            "sell_price": 135.0,
            "stock": 16,
            "min_limit": 5,
            "unit": "pkt",
            "expiry": (today + timedelta(days=95)).isoformat(),
            "sold_qty": 3,
            "needs_cost_review": False,
        },
        {
            "id": "P102",
            "brand": "India Gate",
            "name": "Basmati Rice 5kg",
            "category": "Grocery",
            "buy_price": 350.0,
            "sell_price": 420.0,
            "stock": 3,
            "min_limit": 5,
            "unit": "bag",
            "expiry": (today + timedelta(days=24)).isoformat(),
            "sold_qty": 1,
            "needs_cost_review": False,
        },
        {
            "id": "P103",
            "brand": "Surf Excel",
            "name": "Matic Liquid 1L",
            "category": "Home Care",
            "buy_price": 165.0,
            "sell_price": 210.0,
            "stock": 9,
            "min_limit": 4,
            "unit": "btl",
            "expiry": (today - timedelta(days=4)).isoformat(),
            "sold_qty": 0,
            "needs_cost_review": False,
        },
    ]


def _seed_demo_bills() -> List[Dict[str, Any]]:
    now = datetime.now()

    return [
        {
            "bill_id": "B1001",
            "timestamp": (now - timedelta(days=12)).isoformat(timespec="seconds"),
            "customer": "Ramesh Kirani",
            "phone": "9845011122",
            "payment_mode": "Cash",
            "items": [
                {
                    "id": "P101",
                    "name": "Sunlite Oil 1L",
                    "qty": 2,
                    "sell_price": 135.0,
                    "buy_price": 110.0,
                }
            ],
            "total": 270.0,
            "profit": 50.0,
            "status": "PAID",
            "returned_qty": {},
        },
        {
            "bill_id": "B1002",
            "timestamp": (now - timedelta(days=3)).isoformat(timespec="seconds"),
            "customer": "Suma Provision",
            "phone": "9845022233",
            "payment_mode": "UPI",
            "items": [
                {
                    "id": "P102",
                    "name": "Basmati Rice 5kg",
                    "qty": 1,
                    "sell_price": 420.0,
                    "buy_price": 350.0,
                }
            ],
            "total": 420.0,
            "profit": 70.0,
            "status": "PAID",
            "returned_qty": {},
        },
        {
            "bill_id": "B1003",
            "timestamp": now.isoformat(timespec="seconds"),
            "customer": "Walk-in",
            "phone": "",
            "payment_mode": "Split",
            "items": [
                {
                    "id": "P101",
                    "name": "Sunlite Oil 1L",
                    "qty": 1,
                    "sell_price": 135.0,
                    "buy_price": 110.0,
                }
            ],
            "total": 135.0,
            "profit": 25.0,
            "status": "PAID",
            "returned_qty": {},
        },
    ]


def _build_demo_record() -> Dict[str, Any]:
    now_iso = datetime.now().isoformat(timespec="seconds")

    return {
        "shop_id": "demo_shop",
        "shop_name": "Chandralekha General Store",
        "contact": "Hosapete, Karnataka",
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
        "products": _seed_demo_products(),
        "bills": _seed_demo_bills(),
        "holds": [
            {
                "hold_id": "H101",
                "timestamp": now_iso,
                "customer": "Walk-in",
                "items": [
                    {
                        "id": "P101",
                        "name": "Sunlite Oil 1L",
                        "qty": 2,
                        "sell_price": 135.0,
                        "buy_price": 110.0,
                    }
                ],
                "total": 270.0,
                "status": "HELD",
            }
        ],
        "returns": [],
        "promos": [],
        "is_demo": True,
    }


def ensure_demo_shop(data: Dict[str, Any]) -> Dict[str, Any]:
    shops = data.setdefault("shops", {})
    users = data.setdefault("users", {})

    existing = shops.get("demo_shop") or users.get("demo_shop")

    if not isinstance(existing, dict):
        rec = _build_demo_record()
        shops["demo_shop"] = rec
        users["demo_shop"] = rec
        return data

    existing.setdefault("shop_id", "demo_shop")
    existing.setdefault("shop_name", "Chandralekha General Store")
    existing.setdefault("contact", "Hosapete, Karnataka")
    existing.setdefault("owner_password", hash_secret("owner123"))
    existing.setdefault("user_password", hash_secret("demo123"))
    existing.setdefault("password", hash_secret("demo123"))
    existing.setdefault(
        "workers",
        {
            "worker_1": {
                "label": "Counter Staff 1",
                "pin_hash": hash_secret("demo123"),
                "active": True,
            }
        },
    )

    if not existing.get("products"):
        existing["products"] = _seed_demo_products()

    if not existing.get("bills"):
        existing["bills"] = _seed_demo_bills()

    existing.setdefault("holds", [])
    existing.setdefault("returns", [])
    existing.setdefault("promos", [])
    existing["is_demo"] = True

    shops["demo_shop"] = existing
    users["demo_shop"] = existing

    return data


def reset_demo_shop_data(data: Dict[str, Any]) -> Dict[str, Any]:
    rec = _build_demo_record()
    data.setdefault("shops", {})["demo_shop"] = rec
    data.setdefault("users", {})["demo_shop"] = rec
    return data


def authenticate_shop_session(
    data: Dict[str, Any],
    shop_id_raw: str,
    role: str,
    secret: str,
    worker_id_raw: str = "worker_1",
) -> Tuple[bool, str, Optional[str], Optional[str]]:

    sid = normalize_shop_id(shop_id_raw)

    shops = data.get("shops") or {}
    users = data.get("users") or {}
    rec = shops.get(sid) or users.get(sid)

    if not isinstance(rec, dict):
        return False, f"Workspace '{sid}' not found.", None, None

    role_key = str(role or "").strip().lower()

    if role_key == "owner":
        owner_hash = str(rec.get("owner_password") or "")

        if not _verify_secret(secret, owner_hash):
            return False, "Invalid Owner password.", None, None

        return True, "Signed in as Owner.", sid, None

    # Existing app uses "user" for worker accounts.
    if role_key not in ("worker", "user"):
        return False, "Invalid account type.", None, None

    wid = normalize_worker_id(worker_id_raw)
    workers = rec.get("workers") or {}
    w_rec = workers.get(wid)

    if isinstance(w_rec, dict):
        if not w_rec.get("active", True):
            return False, f"Worker '{wid}' is inactive.", None, None

        if _verify_secret(secret, str(w_rec.get("pin_hash") or "")):
            return True, "Signed in as Worker.", sid, wid

        return False, "Invalid Worker password or PIN.", None, None

    fallback_hash = str(
        rec.get("user_password") or rec.get("password") or ""
    )

    if _verify_secret(secret, fallback_hash):
        return True, "Signed in as Worker.", sid, wid

    return False, "Invalid Worker credentials.", None, None
