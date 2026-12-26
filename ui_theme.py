import io
from typing import Any, Dict, Iterable, List, Optional, Tuple

from PIL import Image, ImageDraw


def format_currency(amount: float) -> str:
    return f"₹{amount:,.2f}"


def format_unit_price(amount: float, unit: str = "unit") -> str:
    u = (unit or "unit").strip()
    return f"{format_currency(amount)} / {u}"


def role_badge(role: str, worker_id: Optional[str] = None) -> str:
    if role == "owner":
        return "Owner Mode (Full Access)"
    wid = worker_id or "worker_1"
    return f"Worker Mode ({wid} · Cost Hidden)"


def stock_status_label(stock: int, min_limit: int, days_left: Optional[int]) -> str:
    if days_left is not None and days_left < 0:
        return f"🔴 EXPIRED ({abs(days_left)}d overdue)"
    if stock <= 0:
        return "🔴 OUT OF STOCK"
    if stock <= min_limit:
        return "🟠 LOW STOCK — Refill Needed"
    if days_left is not None and days_left <= 30:
        return f"🟡 Expiring Soon ({days_left}d left)"
    if days_left is not None:
        return f"🟢 Fresh ({days_left}d left)"
    return "🟢 In Stock"


def payment_split_summary(bills: Iterable[Dict[str, Any]]) -> Tuple[float, float, float]:
    cash_total = 0.0
    upi_total = 0.0
    split_total = 0.0
    for b in bills:
        mode = str(b.get("payment_mode", "Cash")).strip().lower()
        amt = float(b.get("total") or 0.0)
        if mode == "upi":
            upi_total += amt
        elif mode == "split":
            split_total += amt
        else:
            cash_total += amt
    return round(cash_total, 2), round(upi_total, 2), round(split_total, 2)


def decode_valid_image_bytes(raw: Optional[bytes], max_side: int = 900) -> Optional[bytes]:
    if not raw:
        return None
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            img = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
            img.thumbnail((max_side, max_side))
            out = io.BytesIO()
            fmt = "PNG" if img.mode == "RGBA" else "JPEG"
            img.save(out, format=fmt, quality=88 if fmt == "JPEG" else None)
            return out.getvalue()
    except Exception:
        return None


def load_image_bytes_safe(path: Optional[str]) -> Optional[bytes]:
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            raw = f.read()
        return decode_valid_image_bytes(raw)
    except OSError:
        return None


def build_category_badge_bytes(name: str, category: str, size: int = 180) -> bytes:
    palette: List[Tuple[int, int, int]] = [
        (37, 99, 235),
        (16, 185, 129),
        (217, 119, 6),
        (124, 58, 237),
        (220, 38, 38),
    ]
    idx = sum(ord(ch) for ch in (category or "General")) % len(palette)
    bg = palette[idx]
    img = Image.new("RGB", (size, size), bg)
    draw = ImageDraw.Draw(img)
    initials = "".join(part[0].upper() for part in (name or "SKU").split()[:2]) or "SKU"
    draw.rectangle([14, 14, size - 14, size - 14], outline=(255, 255, 255), width=3)
    draw.text((size // 2 - 22, size // 2 - 18), initials, fill=(255, 255, 255))
    draw.text((18, size - 36), (category or "General")[:18], fill=(240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
