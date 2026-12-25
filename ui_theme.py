import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover
    Image = None
    ImageDraw = None

CATEGORY_COLORS: Dict[str, Tuple[int, int, int]] = {
    "Grocery": (34, 139, 34),
    "Home Care": (30, 115, 190),
    "Snacks": (210, 120, 25),
    "Beverages": (120, 75, 160),
    "Personal Care": (185, 65, 110),
}


def format_currency(amount: float) -> str:
    try:
        val = float(amount)
    except (TypeError, ValueError):
        val = 0.0
    return f"₹{val:,.2f}"


def format_unit_price(amount: float, unit: str = "unit") -> str:
    clean_unit = (unit or "unit").strip()
    return f"{format_currency(amount)} / {clean_unit}"


def role_badge(role: str, worker_id: Optional[str] = None) -> str:
    if role == "owner":
        return "Owner Mode (Full Access)"
    label = worker_id or "worker_1"
    return f"Worker Mode ({label} · Cost Hidden)"


def stock_status_label(stock: int, min_limit: int, days_left: Optional[int]) -> str:
    if days_left is not None and days_left < 0:
        return f"🔴 EXPIRED ({abs(days_left)}d overdue)"
    if stock <= min_limit:
        return "🟠 LOW STOCK — Refill Needed"
    if days_left is not None and days_left <= 30:
        return f"🟡 Expiring in {days_left}d — Return Guard"
    if days_left is not None:
        return f"🟢 Fresh ({days_left}d left)"
    return "🟢 In Stock"


def payment_split_summary(bills: List[Dict[str, Any]]) -> Tuple[float, float, float]:
    cash_total = 0.0
    upi_total = 0.0
    split_total = 0.0
    for b in bills:
        if b.get("status") == "VOID":
            continue
        try:
            amt = float(b.get("total", 0.0) or 0.0)
        except (TypeError, ValueError):
            amt = 0.0
        mode = str(b.get("payment_mode", "Cash")).strip().lower()
        if mode == "upi":
            upi_total += amt
        elif mode == "split":
            split_total += amt
        else:
            cash_total += amt
    return round(cash_total, 2), round(upi_total, 2), round(split_total, 2)


def build_category_badge_bytes(
    name: str,
    category: str = "General",
    size: int = 240,
) -> Optional[bytes]:
    if Image is None or ImageDraw is None:
        return None
    bg = CATEGORY_COLORS.get(category, (60, 80, 110))
    img = Image.new("RGB", (size, size), bg)
    draw = ImageDraw.Draw(img)
    clean_name = (name or "SKU").strip()
    initials = "".join(part[0].upper() for part in clean_name.split()[:2]) or "SKU"
    draw.rectangle([14, 14, size - 14, size - 14], outline=(245, 245, 245), width=3)
    draw.text((28, 30), (category or "General")[:16], fill=(235, 245, 235))
    draw.text((size // 2 - 22, size // 2 - 10), initials[:4], fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def load_image_bytes_safe(path: Optional[Path]) -> Optional[bytes]:
    if path is None or not path.is_file():
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None
