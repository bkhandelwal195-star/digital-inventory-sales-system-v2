import io
from pathlib import Path
from typing import Optional

try:
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover
    Image = None
    ImageDraw = None

CATEGORY_COLORS = {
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


def role_badge(role: str, worker_id: Optional[str] = None) -> str:
    if role == "owner":
        return "Owner Mode (Full Access)"
    label = worker_id or "worker_1"
    return f"Worker Mode ({label} · Cost Hidden)"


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
