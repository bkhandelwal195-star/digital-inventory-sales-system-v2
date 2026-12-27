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
    """Create a clear, labelled illustration when a real product photo is missing."""
    palette: List[Tuple[int, int, int]] = [
        (37, 99, 235), (16, 125, 94), (190, 103, 15),
        (104, 73, 190), (190, 48, 55),
    ]
    idx = sum(ord(ch) for ch in (category or "General")) % len(palette)
    bg = palette[idx]
    img = Image.new("RGB", (size, size), bg)
    draw = ImageDraw.Draw(img)
    try:
        f_big = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", max(28, int(size * .34)))
        f_small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", max(11, int(size * .085)))
    except OSError:
        f_big = ImageFont.load_default()
        f_small = ImageFont.load_default()
    initials = "".join(part[0].upper() for part in (name or "SKU").split()[:2]) or "SKU"
    draw.rounded_rectangle([8, 8, size - 8, size - 8], radius=max(12, size // 12), outline=(255, 255, 255), width=max(2, size // 55))
    draw.text((size // 2, int(size * .43)), initials, anchor="mm", font=f_big, fill=(255, 255, 255))
    cat = (category or "General").upper()[:18]
    draw.rounded_rectangle((12, size - max(34, int(size * .22)), size - 12, size - 12), radius=8, fill=(12, 25, 58))
    draw.text((size // 2, size - max(23, int(size * .115))), cat, anchor="mm", font=f_small, fill=(255, 255, 255))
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
    theme: str = "Royal Blue",
    image_is_illustration: bool = False,
) -> bytes:
    """Create a polished, social-media-ready shop advertisement using Pillow."""
    palettes = {
        "Royal Blue": ((12, 25, 58), (37, 99, 235), (255, 194, 61), (239, 246, 255)),
        "Fresh Green": ((8, 55, 43), (16, 145, 92), (255, 220, 92), (239, 255, 246)),
        "Festive Orange": ((92, 31, 13), (235, 91, 27), (255, 218, 104), (255, 247, 235)),
    }
    navy, accent, highlight, paper = palettes.get(theme, palettes["Royal Blue"])
    canvas = Image.new("RGB", (width, height), paper)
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

    def fit_text(text: str, max_width: int, size: int, bold: bool = True):
        f = font(size, bold)
        while size > 20 and draw.textbbox((0, 0), text, font=f)[2] > max_width:
            size -= 2
            f = font(size, bold)
        return f

    # Deep colour header with a bright accent band and decorative circles.
    draw.rectangle((0, 0, width, 390), fill=navy)
    draw.ellipse((width - 330, -190, width + 130, 270), fill=accent)
    draw.ellipse((-170, 245, 180, 595), fill=accent)
    draw.rounded_rectangle((62, 58, width - 62, 245), radius=42, fill=accent)
    shop = (shop_name or "YOUR SHOP").strip().upper()[:36]
    initials = "".join(x[0] for x in shop.split()[:2]) or "S"
    draw.ellipse((92, 91, 220, 219), fill=navy, outline=highlight, width=5)
    draw.text((156, 155), initials, anchor="mm", font=font(58, True), fill=highlight)
    draw.text((250, 102), shop, font=fit_text(shop, width - 365, 58), fill="white")
    draw.text((254, 177), "YOUR DAILY SHOPPING, MADE BETTER", font=font(23, True), fill=(239, 245, 255))

    # Headline area.
    draw.rounded_rectangle((95, 300, width - 95, 385), radius=28, fill=highlight)
    draw.text((width // 2, 343), "SPECIAL DEALS • LIMITED TIME", anchor="mm", font=font(34, True), fill=navy)

    # Product stage with soft shadow, framed photo and small ribbon.
    shadow = (92, 435, width - 92, 965)
    draw.rounded_rectangle((shadow[0] + 10, shadow[1] + 14, shadow[2] + 10, shadow[3] + 14), radius=46, fill=(211, 220, 231))
    draw.rounded_rectangle(shadow, radius=46, fill=(255, 255, 255), outline=(229, 234, 241), width=4)
    photo_box = (145, 470, width - 145, 920)
    if product_photo:
        try:
            with Image.open(io.BytesIO(product_photo)) as source:
                photo = ImageOps.contain(source.convert("RGBA"), (photo_box[2] - photo_box[0], photo_box[3] - photo_box[1]))
            px = (width - photo.width) // 2
            py = photo_box[1] + ((photo_box[3] - photo_box[1]) - photo.height) // 2
            canvas.paste(photo, (px, py), photo if photo.mode == "RGBA" else None)
        except Exception:
            draw.text((width // 2, 690), "PRODUCT", anchor="mm", font=font(70, True), fill=accent)
    else:
        draw.rounded_rectangle((300, 565, width - 300, 825), radius=42, fill=paper, outline=accent, width=7)
        draw.text((width // 2, 650), "PRODUCT", anchor="mm", font=font(58, True), fill=accent)
        draw.text((width // 2, 735), "PHOTO NOT ADDED", anchor="mm", font=font(25, True), fill=navy)

    # Product name and offer panel.
    name = (product_name or "Daily Essentials").strip()
    name_font = fit_text(name, width - 160, 56)
    draw.text((width // 2, 1015), name, anchor="mm", font=name_font, fill=navy)
    if price_text:
        draw.rounded_rectangle((185, 1070, width - 185, 1180), radius=36, fill=(206, 48, 55))
        draw.text((width // 2, 1125), price_text[:34], anchor="mm", font=fit_text(price_text[:34], width - 430, 48), fill="white")
    else:
        draw.rounded_rectangle((245, 1070, width - 245, 1180), radius=36, fill=accent)
        draw.text((width // 2, 1125), "GREAT VALUE • SHOP TODAY", anchor="mm", font=font(32, True), fill="white")

    hook = (promo_line or "Visit us today for great value!").strip()
    draw.text((width // 2, 1225), hook[:68], anchor="mm", font=fit_text(hook[:68], width - 130, 29), fill=navy)
    draw.rectangle((0, 1280, width, height), fill=navy)
    footer = (shop_contact or "VISIT US TODAY").strip()[:70]
    draw.text((width // 2, 1315), footer, anchor="mm", font=fit_text(footer, width - 100, 25), fill="white")
    if image_is_illustration:
        draw.rounded_rectangle((width - 365, 900, width - 120, 945), radius=16, fill=highlight)
        draw.text((width - 242, 922), "ILLUSTRATION", anchor="mm", font=font(18, True), fill=navy)

    output = io.BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    return output.getvalue()
