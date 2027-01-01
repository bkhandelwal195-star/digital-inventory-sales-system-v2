import io
import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageOps


def format_currency(amount: float) -> str:
    try:
        value = float(amount)
        return f"₹{value:,.2f}" if math.isfinite(value) else "₹0.00"
    except (TypeError, ValueError, OverflowError):
        return "₹0.00"


def format_unit_price(amount: float, unit: str = "unit") -> str:
    u = (unit or "unit").strip()
    return f"{format_currency(amount)} / {u}"


def role_badge(role: str, worker_id: Optional[str] = None) -> str:
    if role == "owner":
        return "Owner Mode (Full Access)"
    wid = worker_id or "worker_1"
    return f"Worker Mode ({wid} · Cost Hidden)"


def stock_status_label(
    stock: int,
    min_limit: int,
    days_left: Optional[int]
) -> str:
    if days_left is not None and days_left < 0:
        return f"EXPIRED ({abs(days_left)} days overdue)"
    if stock <= 0:
        return "OUT OF STOCK"
    if days_left is not None and days_left <= 7:
        return f"EXPIRING SOON ({days_left} days)"
    if stock <= min_limit:
        return "LOW STOCK - REFILL NEEDED"
    if days_left is not None and days_left <= 30:
        return f"EXPIRING SOON ({days_left} days)"
    if days_left is not None:
        return f"IN STOCK - {days_left} days to expiry"
    return "IN STOCK"


def payment_split_summary(
    bills: Iterable[Dict[str, Any]]
) -> Tuple[float, float, float]:
    cash_total = 0.0
    upi_total = 0.0
    split_total = 0.0

    for bill in bills:
        mode = str(bill.get("payment_mode", "Cash")).strip().lower()
        try:
            amount = float(bill.get("total") or 0.0)
        except (TypeError, ValueError):
            amount = 0.0

        if mode == "upi":
            upi_total += amount
        elif mode == "split":
            split_total += amount
        else:
            cash_total += amount

    return (
        round(cash_total, 2),
        round(upi_total, 2),
        round(split_total, 2),
    )


def decode_valid_image_bytes(
    raw: Optional[bytes],
    max_side: int = 1200
) -> Optional[bytes]:
    if not raw:
        return None
    max_side = max(64, int(max_side))

    try:
        with Image.open(io.BytesIO(raw)) as image:
            image.verify()

        with Image.open(io.BytesIO(raw)) as image:
            image = ImageOps.exif_transpose(image)

            if image.mode in ("RGBA", "LA"):
                image = image.convert("RGBA")
            else:
                image = image.convert("RGB")

            image.thumbnail((max_side, max_side))

            output = io.BytesIO()

            if image.mode == "RGBA":
                image.save(output, format="PNG", optimize=True)
            else:
                image.save(
                    output,
                    format="JPEG",
                    quality=88,
                    optimize=True
                )

            return output.getvalue()

    except Exception:
        return None


def load_image_bytes_safe(
    path: Optional[str]
) -> Optional[bytes]:
    if not path:
        return None

    try:
        with open(path, "rb") as file:
            return decode_valid_image_bytes(file.read())
    except OSError:
        return None


def build_category_badge_bytes(
    name: str,
    category: str,
    size: int = 180
) -> bytes:
    """
    Compatibility helper.
    Displays a neutral missing-photo tile, not an invented product image.
    """
    size = max(120, int(size))
    image = Image.new("RGB", (size, size), (241, 245, 249))
    draw = ImageDraw.Draw(image)

    try:
        font = ImageFont.truetype(
            "DejaVuSans-Bold.ttf",
            max(12, size // 11)
        )
    except OSError:
        font = ImageFont.load_default()

    draw.rounded_rectangle(
        (5, 5, size - 5, size - 5),
        radius=16,
        fill=(241, 245, 249),
        outline=(148, 163, 184),
        width=3
    )

    draw.text(
        (size // 2, size // 2 - 15),
        "NO PHOTO",
        anchor="mm",
        font=font,
        fill=(51, 65, 85)
    )

    try:
        small_font = ImageFont.truetype(
            "DejaVuSans.ttf",
            max(9, size // 18)
        )
    except OSError:
        small_font = ImageFont.load_default()

    label = (category or "PRODUCT").strip().upper()[:18]
    draw.text(
        (size // 2, size - 28),
        label,
        anchor="mm",
        font=small_font,
        fill=(100, 116, 139)
    )

    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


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
    """Generate a retail advertisement using the supplied real product photo."""

    width = max(600, int(width))
    height = max(750, int(height))

    palettes = {
        "Royal Blue": (
            (15, 23, 42),
            (37, 99, 235),
            (250, 204, 21),
            (239, 246, 255),
        ),
        "Fresh Green": (
            (6, 54, 42),
            (22, 145, 95),
            (253, 224, 71),
            (240, 253, 244),
        ),
        "Festive Orange": (
            (124, 45, 18),
            (234, 88, 12),
            (253, 224, 71),
            (255, 247, 237),
        ),
    }

    navy, accent, highlight, paper = palettes.get(
        theme, palettes["Royal Blue"]
    )

    canvas = Image.new("RGB", (width, height), paper)
    draw = ImageDraw.Draw(canvas)

    def font(size: int, bold: bool = False):
        candidates = [
            (
                "/usr/share/fonts/truetype/dejavu/"
                + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
            ),
            "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        ]

        for path in candidates:
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue

        return ImageFont.load_default()

    def fit_text(value: str, max_width: int, size: int):
        size = max(16, size)

        while size > 16:
            selected = font(size, True)
            bounds = draw.textbbox((0, 0), value, font=selected)

            if bounds[2] - bounds[0] <= max_width:
                return selected

            size -= 2

        return font(16, True)

    def wrap_text(value: str, selected_font, max_width: int):
        words = str(value or "").split()
        lines = []
        current = ""

        for word in words:
            candidate = f"{current} {word}".strip()
            bounds = draw.textbbox(
                (0, 0),
                candidate,
                font=selected_font
            )

            if bounds[2] - bounds[0] <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word

        if current:
            lines.append(current)

        return lines

    # Header
    draw.rectangle((0, 0, width, 340), fill=navy)
    draw.ellipse(
        (width - 300, -180, width + 120, 240),
        fill=accent
    )

    shop = (shop_name or "YOUR SHOP").strip().upper()[:45]
    initials = "".join(
        word[0] for word in shop.split()[:2]
    ) or "S"

    draw.rounded_rectangle(
        (55, 48, width - 55, 210),
        radius=35,
        fill=accent
    )

    draw.ellipse(
        (82, 68, 195, 181),
        fill=navy,
        outline=highlight,
        width=4
    )

    draw.text(
        (138, 124),
        initials,
        anchor="mm",
        font=font(48, True),
        fill=highlight
    )

    draw.text(
        (220, 85),
        shop,
        font=fit_text(shop, width - 300, 48),
        fill=(255, 255, 255)
    )

    draw.text(
        (224, 150),
        "QUALITY PRODUCTS • GREAT VALUE",
        font=font(19, True),
        fill=(226, 232, 240)
    )

    draw.rounded_rectangle(
        (100, 265, width - 100, 335),
        radius=22,
        fill=highlight
    )

    draw.text(
        (width // 2, 300),
        "SPECIAL OFFER",
        anchor="mm",
        font=font(31, True),
        fill=navy
    )

    # Product photo area
    box = (85, 380, width - 85, 900)

    draw.rounded_rectangle(
        box,
        radius=35,
        fill=(255, 255, 255),
        outline=(203, 213, 225),
        width=3
    )

    photo_loaded = False

    if product_photo:
        try:
            with Image.open(io.BytesIO(product_photo)) as source:
                photo = ImageOps.exif_transpose(source).convert("RGB")
                photo = ImageOps.contain(
                    photo,
                    (box[2] - box[0] - 50, box[3] - box[1] - 50)
                )
                x = (width - photo.width) // 2
                y = box[1] + (box[3] - box[1] - photo.height) // 2
                canvas.paste(photo, (x, y))
                photo_loaded = True
        except Exception:
            photo_loaded = False

    if not photo_loaded:
        draw.text(
            (width // 2, 600), "PRODUCT PHOTO", anchor="mm",
            font=font(42, True), fill=(100, 116, 139)
        )
        draw.text(
            (width // 2, 665), "REAL PHOTO NOT ADDED", anchor="mm",
            font=font(22, True), fill=(148, 163, 184)
        )
    elif image_is_illustration:
        draw.rounded_rectangle((width // 2 - 175, 850, width // 2 + 175, 890), radius=12, fill=navy)
        draw.text(
            (width // 2, 870), "ILLUSTRATION • NOT PRODUCT PHOTO", anchor="mm",
            font=font(15, True), fill=(255, 255, 255)
        )

    # Product name wraps to two lines rather than overflowing the poster.
    name = (product_name or "Product").strip()
    name_font = fit_text(name, width - 140, 42)
    name_lines = wrap_text(name, name_font, width - 140)[:2]
    name_y = 938 if len(name_lines) > 1 else 960
    for line in name_lines:
        draw.text((width // 2, name_y), line, anchor="mm", font=name_font, fill=navy)
        name_y += 42

    # Price panel
    if price_text:
        draw.rounded_rectangle(
            (170, 1010, width - 170, 1120),
            radius=30,
            fill=(190, 35, 45)
        )

        draw.text(
            (width // 2, 1065),
            str(price_text)[:45],
            anchor="mm",
            font=fit_text(str(price_text)[:45], width - 370, 43),
            fill=(255, 255, 255)
        )

    # Promotional message
    message = (
        promo_line or "Visit us today for great value!"
    ).strip()

    message_font = font(25, True)
    message_lines = wrap_text(
        message[:120],
        message_font,
        width - 150
    )[:2]

    y = 1160

    for line in message_lines:
        draw.text(
            (width // 2, y),
            line,
            anchor="mm",
            font=message_font,
            fill=navy
        )
        y += 36

    # Footer
    draw.rectangle(
        (0, height - 85, width, height),
        fill=navy
    )

    contact = (shop_contact or "VISIT US TODAY").strip()[:90]

    draw.text(
        (width // 2, height - 43),
        contact,
        anchor="mm",
        font=fit_text(contact, width - 80, 23),
        fill=(255, 255, 255)
    )

    output = io.BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    return output.getvalue()
