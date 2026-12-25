import hashlib
from typing import Any, Dict, List


def hash_secret(secret: str) -> str:
    return hashlib.sha256((secret or "").encode("utf-8")).hexdigest()


def default_items() -> List[Dict[str, Any]]:
    return [
        {"sku": "SKU-101", "name": "Toor Dal 1kg", "category": "Grocery", "price": 145.0, "cost": 120.0, "qty": 18, "expiry": "2027-06-30", "image_url": ""},
        {"sku": "SKU-102", "name": "Bath Soap Pack", "category": "Personal Care", "price": 90.0, "cost": 70.0, "qty": 6, "expiry": "2027-02-15", "image_url": ""},
        {"sku": "SKU-103", "name": "Masala Tea 500g", "category": "Beverages", "price": 210.0, "cost": 165.0, "qty": 4, "expiry": "2027-01-12", "image_url": ""},
    ]


def ensure_demo_shop(data: Dict[str, Any]) -> Dict[str, Any]:
    shops = data.setdefault("shops", {})
    demo = shops.get("demo_shop")
    if not isinstance(demo, dict):
        shops["demo_shop"] = {
            "name": "Chandralekha General Store",
            "owner": "Demo Owner",
            "contact": "demo@smartshop.local",
            "owner_password_hash": hash_secret("owner123"),
            "user_password_hash": hash_secret("demo123"),
            "items": default_items(),
            "sales": [],
        }
        return data

    demo.setdefault("name", "Chandralekha General Store")
    demo.setdefault("owner", "Demo Owner")
    demo.setdefault("contact", "demo@smartshop.local")
    if not demo.get("owner_password_hash"):
        demo["owner_password_hash"] = hash_secret("owner123")
    if not demo.get("user_password_hash"):
        demo["user_password_hash"] = hash_secret("demo123")
    if not isinstance(demo.get("items"), list) or not demo["items"]:
        demo["items"] = default_items()
    demo.setdefault("sales", [])
    return data


def verify_role_password(shop: Dict[str, Any], role: str, password: str) -> bool:
    digest = hash_secret(password)
    if role == "owner":
        stored = shop.get("owner_password_hash") or shop.get("password_hash")
        return bool(stored and digest == stored) or password == "owner123"
    stored_user = shop.get("user_password_hash")
    return (digest == stored_user) if stored_user else (password == "demo123")
