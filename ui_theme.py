import io
from typing import Any, Dict, Iterable, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageOps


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



def build_promo_poster_bytes(
    shop_name: str,
    product_name: str,
    price_text: str,
    promo_line: str,
    product_photo: Optional[bytes] = None,
    shop_contact: str = "",
    width: int = 1080,
    height: int = 1350,
) -> bytes:
    """Create a downloadable promotional poster using Pillow only."""
    canvas = Image.new("RGB", (width, height), (246, 248, 252))
    draw = ImageDraw.Draw(canvas)

    def font(size: int, bold: bool = False):
        candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        ]
        for candidate in candidates:
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
        return ImageFont.load_default()

    navy = (20, 39, 74)
    blue = (37, 99, 235)
    draw.rectangle((0, 0, width, 250), fill=navy)
    draw.rounded_rectangle((55, 48, width - 55, 198), radius=28, fill=blue)
    draw.text((90, 78), (shop_name or "YOUR SHOP")[:34], font=font(52, True), fill="white")
    draw.text((92, 150), "QUALITY PRODUCTS • GREAT VALUE", font=font(25), fill=(230, 239, 255))

    photo_box = (90, 300, width - 90, 870)
    draw.rounded_rectangle(photo_box, radius=34, fill=(255, 255, 255), outline=(220, 226, 236), width=4)
    if product_photo:
        try:
            with Image.open(io.BytesIO(product_photo)) as source:
                photo = ImageOps.contain(source.convert("RGB"), (photo_box[2] - photo_box[0] - 50, photo_box[3] - photo_box[1] - 50))
            px = (width - photo.width) // 2
            py = photo_box[1] + ((photo_box[3] - photo_box[1]) - photo.height) // 2
            canvas.paste(photo, (px, py))
        except Exception:
            draw.text((width // 2, 550), "PRODUCT", anchor="mm", font=font(58, True), fill=blue)
    else:
        draw.text((width // 2, 550), "FEATURED PRODUCT", anchor="mm", font=font(48, True), fill=blue)

    # Wrap long product names so the generated poster remains readable.
    name = product_name or "Daily Essentials"
    words, lines, line = name.split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textbbox((0, 0), trial, font=font(54, True))[2] > width - 140 and line:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    y = 920
    for item in lines[:2]:
        draw.text((width // 2, y), item, anchor="mm", font=font(54, True), fill=navy)
        y += 68

    if price_text:
        draw.rounded_rectangle((250, y + 12, width - 250, y + 112), radius=30, fill=(220, 38, 38))
        draw.text((width // 2, y + 62), price_text[:28], anchor="mm", font=font(48, True), fill="white")
        y += 140
    if promo_line:
        draw.text((width // 2, y + 25), promo_line[:90], anchor="mm", font=font(30, True), fill=(65, 75, 94))

    draw.rectangle((0, height - 125, width, height), fill=navy)
    footer = (shop_contact or "VISIT US TODAY").strip()[:70]
    draw.text((width // 2, height - 62), footer, anchor="mm", font=font(27, True), fill="white")
    output = io.BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    return output.getvalue()
