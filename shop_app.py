import base64
import csv
import io
import json
from html import escape as html_escape
import math
import re
import urllib.request
from urllib.parse import quote
from difflib import SequenceMatcher
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st
try:
    from streamlit_autorefresh import st_autorefresh
except Exception:  # Optional convenience; core app works without it.
    st_autorefresh = None

from auth_roles import (
    authenticate_shop_session,
    ensure_demo_shop,
    hash_secret,
    normalize_shop_id,
    reset_demo_shop_data,
)
from languages import LANGUAGE_LABELS, SUPPORTED_LANGUAGES, get_text
from storage_engine import (
    commit_sale,
    load_all_data,
    resolve_demo_asset_path,
    save_all_data,
    shop_lock,
    storage_status,
    storage_warning,
)
from ui_theme import (
    build_category_badge_bytes,
    build_promo_poster_bytes,
    decode_valid_image_bytes,
    format_currency,
    format_unit_price,
    load_image_bytes_safe,
    payment_split_summary,
    role_badge,
    stock_status_label,
)

BACKUP_SCHEMA_VERSION = "smartshop-v2-backup-1"


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError, OverflowError):
        return default

def _bill_cost_review_pending(bill: Dict[str, Any]) -> bool:
    if bool(bill.get("profit_cost_review", False)):
        return True
    for item in bill.get("items", []) if isinstance(bill.get("items", []), list) else []:
        if not isinstance(item, dict):
            continue
        if item.get("needs_cost_review"):
            return True
        if _safe_float(item.get("sell_price")) > 0 and _safe_float(item.get("buy_price")) <= 0:
            return True
    return False



def _search_product_match(query: str, product: Dict[str, Any]) -> bool:
    """Match exact/partial fields first, then tolerate a small single-word typo."""
    q = " ".join(str(query or "").lower().split())
    if not q:
        return True
    fields = [str(product.get(k, "")).lower() for k in ("id", "brand", "name", "category")]
    if any(q in value for value in fields):
        return True
    q_words = q.split()
    field_words = {word for value in fields for word in re.findall(r"[a-z0-9]+", value)}
    if not q_words:
        return False
    for word in q_words:
        if any(SequenceMatcher(None, word, candidate).ratio() >= 0.78 for candidate in field_words):
            continue
        if not any(word in value for value in fields):
            return False
    return True

def _days_left(expiry_str: str) -> Optional[int]:
    if not expiry_str:
        return None
    try:
        exp = date.fromisoformat(str(expiry_str).strip())
        return (exp - date.today()).days
    except ValueError:
        return None


def _next_product_id(products: List[Dict[str, Any]]) -> str:
    max_num = 100
    for item in products:
        pid = str(item.get("id", ""))
        if pid.startswith("P") and pid[1:].isdigit():
            max_num = max(max_num, int(pid[1:]))
    return f"P{max_num + 1}"


def _get_shop_record(data: Dict[str, Any], shop_id: str) -> Optional[Dict[str, Any]]:
    shops = data.setdefault("shops", {})
    users = data.setdefault("users", {})
    rec = shops.get(shop_id) or users.get(shop_id)
    if not isinstance(rec, dict):
        return None
    rec.setdefault("shop_id", shop_id)
    rec.setdefault("shop_name", shop_id)
    rec.setdefault("products", [])
    rec.setdefault("bills", [])
    rec.setdefault("holds", [])
    rec.setdefault("returns", [])
    rec.setdefault("promos", [])
    rec.setdefault("workers", {})
    shops[shop_id] = rec
    users[shop_id] = rec
    return rec


def _load_store() -> Dict[str, Any]:
    """Load the configured store and show a safe, readable error on failure."""
    try:
        return ensure_demo_shop(load_all_data())
    except Exception as exc:
        st.error("SmartShop could not load its configured data store.")
        st.warning(
            "If cloud storage is configured, check the Supabase project, SQL setup and "
            "Streamlit Secrets. The app will not switch to a separate local copy, "
            "because that could split the shop's inventory."
        )
        st.caption(str(exc))
        st.stop()
        return {"shops": {}, "users": {}}


@st.cache_data(ttl=86400, show_spinner=False)
def _fetch_remote_product_image(image_url: str) -> Optional[bytes]:
    try:
        if not image_url.startswith("https://"):
            return None
        request = urllib.request.Request(
            image_url, headers={"User-Agent": "SmartShopManager/2.0 (product catalogue image)"}
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            raw = response.read(5 * 1024 * 1024 + 1)
        if len(raw) > 5 * 1024 * 1024:
            return None
        return decode_valid_image_bytes(raw)
    except Exception:
        return None


def _product_photo_bytes(prod: Dict[str, Any], allow_badge: bool = False) -> Optional[bytes]:
    img_b64 = prod.get("image_b64")
    if isinstance(img_b64, str) and img_b64:
        try:
            raw = base64.b64decode(img_b64.encode("ascii"), validate=True)
            valid = decode_valid_image_bytes(raw)
            if valid:
                return valid
        except Exception:
            pass
    image_url = str(prod.get("image_url", "") or "").strip()
    if image_url:
        valid = _fetch_remote_product_image(image_url)
        if valid:
            return valid
    asset_ref = prod.get("demo_asset")
    if asset_ref:
        path = resolve_demo_asset_path(str(asset_ref))
        raw = load_image_bytes_safe(path)
        valid = decode_valid_image_bytes(raw)
        if valid:
            return valid
    if not allow_badge:
        return None
    return build_category_badge_bytes(
        str(prod.get("name", "SKU")),
        str(prod.get("category", "General")),
        size=180,
    )


def _prepare_upload_photo(uploaded_file: Any) -> Tuple[Optional[str], str, bool]:
    if uploaded_file is None:
        return None, "No photo selected.", True
    raw = uploaded_file.getvalue()
    if len(raw) > 8 * 1024 * 1024:
        return None, "Please choose an image smaller than 8 MB.", False
    normalized = decode_valid_image_bytes(raw)
    if not normalized:
        return (
            None,
            f"Photo '{getattr(uploaded_file, 'name', 'upload')}' could not be read as a valid image.",
            False,
        )
    return base64.b64encode(normalized).decode("ascii"), "Photo verified.", True


def _build_backup_bundle(shop_id: str, shop_rec: Dict[str, Any], lang: str) -> str:
    safe_copy = {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "shop_id": shop_id,
        "lang": lang,
        "shop": {
            "shop_id": shop_id,
            "shop_name": shop_rec.get("shop_name", shop_id),
            "contact": shop_rec.get("contact", ""),
            "owner_password": shop_rec.get("owner_password", ""),
            "user_password": shop_rec.get("user_password", ""),
            "password": shop_rec.get("password", ""),
            "workers": shop_rec.get("workers", {}),
            "products": shop_rec.get("products", []),
            "bills": shop_rec.get("bills", []),
            "holds": shop_rec.get("holds", []),
            "returns": shop_rec.get("returns", []),
            "promos": shop_rec.get("promos", []),
            "is_demo": bool(shop_rec.get("is_demo", False)),
        },
    }
    return json.dumps(safe_copy, indent=2, ensure_ascii=False)


def _validate_and_restore_backup(
    raw_bytes: bytes,
    target_shop_id: str,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        return False, f"Invalid JSON file: {exc}", None
    if not isinstance(parsed, dict):
        return False, "Backup root must be a JSON object.", None
    shop_obj = parsed.get("shop") if isinstance(parsed.get("shop"), dict) else parsed
    required_lists = ("products", "bills")
    optional_lists = ("holds", "returns", "promos")
    if any(not isinstance(shop_obj.get(key), list) for key in required_lists):
        return False, "Backup missing valid 'products' or 'bills' lists.", None
    if any(not isinstance(shop_obj.get(key, []), list) for key in optional_lists):
        return False, "Backup contains an invalid holds, returns, or promos list.", None
    if not isinstance(shop_obj.get("workers", {}), dict):
        return False, "Backup contains invalid worker account data.", None
    for key in required_lists + optional_lists:
        if any(not isinstance(item, dict) for item in shop_obj.get(key, [])):
            return False, f"Backup contains an invalid record in '{key}'.", None
    src_shop_id = normalize_shop_id(
        str(parsed.get("shop_id") or shop_obj.get("shop_id") or target_shop_id)
    )
    if src_shop_id and src_shop_id != target_shop_id:
        return False, f"Backup belongs to '{src_shop_id}', not active shop '{target_shop_id}'.", None
    restored = dict(shop_obj)
    restored["shop_id"] = target_shop_id
    restored.setdefault("shop_name", target_shop_id)
    restored.setdefault("holds", [])
    restored.setdefault("returns", [])
    restored.setdefault("promos", [])
    restored.setdefault("workers", {})
    return True, "Backup validated.", restored


def _bills_csv(bills: List[Dict[str, Any]], is_owner: bool) -> str:
    buf = io.StringIO()
    cols = ["bill_id", "timestamp", "customer", "phone", "payment_mode", "total", "status"]
    if is_owner:
        cols.extend(["profit_known_costs", "profit_cost_review_pending"])
    writer = csv.DictWriter(buf, fieldnames=cols)
    writer.writeheader()
    for b in bills:
        row = {
            "bill_id": b.get("bill_id", ""),
            "timestamp": b.get("timestamp", ""),
            "customer": b.get("customer", ""),
            "phone": b.get("phone", ""),
            "payment_mode": b.get("payment_mode", "Cash"),
            "total": max(0.0, _safe_float(b.get("total")) - _safe_float(b.get("refund_total"))),
            "status": b.get("status", "PAID"),
        }
        if is_owner:
            row["profit_known_costs"] = (_safe_float(b.get("profit")) - _safe_float(b.get("profit_refund")))
            row["profit_cost_review_pending"] = _bill_cost_review_pending(b)
        writer.writerow(row)
    return buf.getvalue()



def _sales_xlsx(bills: List[Dict[str, Any]], is_owner: bool, shop_name: str) -> bytes:
    """Create a genuine Excel workbook with sales and item-level sheets."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Sales Summary"
    headers = ["Bill Number", "Date & Time", "Customer", "Phone", "Payment", "Bill Amount", "Status"]
    if is_owner:
        headers.extend(["Profit (known costs)", "Cost Review Pending"])
    ws.append([shop_name])
    ws.append(["Sales report generated", datetime.now().strftime("%Y-%m-%d %H:%M")])
    ws.append(headers)
    items_ws = wb.create_sheet("Sold Items")
    items_ws.append(["Bill Number", "Date & Time", "Product", "Quantity", "Unit Price", "Line Total"])
    for bill in bills:
        row = [bill.get("bill_id", ""), bill.get("timestamp", ""), bill.get("customer", "Walk-in"), bill.get("phone", ""), bill.get("payment_mode", "Cash"), max(0.0, _safe_float(bill.get("total")) - _safe_float(bill.get("refund_total"))), bill.get("status", "PAID")]
        if is_owner:
            row.extend([
                (_safe_float(bill.get("profit")) - _safe_float(bill.get("profit_refund"))),
                _bill_cost_review_pending(bill),
            ])
        ws.append(row)
        returned_map = bill.get("returned_qty", {}) if isinstance(bill.get("returned_qty", {}), dict) else {}
        for item_index, item in enumerate(bill.get("items", [])):
            qty = _safe_int(item.get("qty"))
            returned = max(0, _safe_int(returned_map.get(str(item_index), 0)))
            net_qty = max(0, qty - returned)
            price = _safe_float(item.get("sell_price"))
            items_ws.append([bill.get("bill_id", ""), bill.get("timestamp", ""), item.get("name", ""), net_qty, price, round(net_qty * price, 2)])
    for sheet in (ws, items_ws):
        header_row = 3 if sheet is ws else 1
        for cell in sheet[header_row]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="183B56")
            cell.alignment = Alignment(vertical="center")
        sheet.freeze_panes = f"A{header_row+1}"
        sheet.auto_filter.ref = sheet.dimensions if sheet is items_ws else f"A{header_row}:{get_column_letter(sheet.max_column)}{sheet.max_row}"
        for col in sheet.columns:
            letter = get_column_letter(col[0].column)
            width = min(34, max(12, max(len(str(c.value or "")) for c in col) + 2))
            sheet.column_dimensions[letter].width = width
    for row in ws.iter_rows(min_row=4, min_col=6, max_col=6 + (1 if is_owner else 0)):
        for cell in row:
            cell.number_format = '₹#,##0.00'
    for row in items_ws.iter_rows(min_row=2, min_col=5, max_col=6):
        for cell in row:
            cell.number_format = '₹#,##0.00'
    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()


def _sales_report_pdf(bills: List[Dict[str, Any]], is_owner: bool, shop_name: str) -> bytes:
    """Create a compact PDF sales report, excluding voided bills and netting refunds."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    valid = [b for b in bills if str(b.get("status", "PAID")).upper() not in {"VOID", "CANCELLED"}]
    net_sales = sum(max(0.0, _safe_float(b.get("total")) - _safe_float(b.get("refund_total"))) for b in valid)
    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=12*mm, leftMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm)
    styles = getSampleStyleSheet()
    story = [Paragraph(escape(str(shop_name)) + " — Sales Report", styles["Title"]),
             Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} | Bills: {len(valid)} | Net sales: ₹{net_sales:.2f}", styles["Normal"]), Spacer(1, 6*mm)]
    headers = ["Bill", "Date", "Customer", "Payment", "Net Amount", "Status"]
    if is_owner:
        headers.extend(["Net Profit (known costs)", "Cost Review"])
    rows = [headers]
    for bill in sorted(valid, key=lambda x: str(x.get("timestamp", ""))):
        row = [escape(str(bill.get("bill_id", ""))), escape(str(bill.get("timestamp", ""))[:19]),
               escape(str(bill.get("customer", "Walk-in"))[:28]), escape(str(bill.get("payment_mode", "Cash"))),
               f"₹{max(0.0, _safe_float(bill.get('total')) - _safe_float(bill.get('refund_total'))):.2f}",
               escape(str(bill.get("status", "PAID")))]
        if is_owner:
            row.extend([
                f"₹{(_safe_float(bill.get('profit')) - _safe_float(bill.get('profit_refund'))):.2f}",
                "Pending" if _bill_cost_review_pending(bill) else "Complete",
            ])
        rows.append(row)
    table = Table(rows, repeatRows=1)
    table.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), colors.HexColor("#183B56")),
                               ("TEXTCOLOR", (0,0), (-1,0), colors.white),
                               ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
                               ("GRID", (0,0), (-1,-1), 0.35, colors.HexColor("#D7DEE5")),
                               ("FONTSIZE", (0,0), (-1,-1), 8), ("PADDING", (0,0), (-1,-1), 5),
                               ("VALIGN", (0,0), (-1,-1), "MIDDLE")]))
    story.append(table)
    doc.build(story)
    return output.getvalue()


def _receipt_pdf(shop_name: str, contact: str, bill: Dict[str, Any]) -> bytes:
    """Create a printable PDF receipt for a completed bill."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A5, rightMargin=14*mm, leftMargin=14*mm, topMargin=12*mm, bottomMargin=12*mm)
    styles = getSampleStyleSheet()
    story = [Paragraph(escape(str(shop_name)), styles["Title"])]
    if contact:
        story.append(Paragraph(escape(str(contact)), styles["Normal"]))
    story += [Spacer(1, 5*mm), Paragraph(f"<b>Bill:</b> {escape(str(bill.get('bill_id','')))} &nbsp;&nbsp; <b>Date:</b> {escape(str(bill.get('timestamp','')))}", styles["Normal"]), Paragraph(f"<b>Customer:</b> {escape(str(bill.get('customer','Walk-in')))}", styles["Normal"]), Spacer(1, 4*mm)]
    rows = [["Item", "Qty", "Rate", "Amount"]]
    for item in bill.get("items", []):
        qty = _safe_int(item.get("qty")); rate = _safe_float(item.get("sell_price"))
        rows.append([Paragraph(escape(str(item.get("name", "Product"))[:80]), styles["Normal"]), str(qty), f"₹{rate:.2f}", f"₹{qty*rate:.2f}"])
    table = Table(rows, colWidths=[58*mm, 12*mm, 24*mm, 25*mm], repeatRows=1)
    table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#183B56")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#D7DEE5")),("ALIGN",(1,1),(-1,-1),"RIGHT"),("PADDING",(0,0),(-1,-1),6)]))
    story += [table, Spacer(1, 5*mm), Paragraph(f"<b>Total: ₹{_safe_float(bill.get('total')):.2f}</b>", styles["Heading2"]), Paragraph(f"Payment: {bill.get('payment_mode','Cash')}", styles["Normal"]), Spacer(1, 8*mm), Paragraph("Thank you! Visit again.", styles["Heading3"])]
    doc.build(story)
    return output.getvalue()

def _init_session() -> None:
    st.session_state.setdefault("lang", "en")
    st.session_state.setdefault("auth_shop_id", None)
    st.session_state.setdefault("auth_role", None)
    st.session_state.setdefault("auth_worker_id", None)
    st.session_state.setdefault("cart", [])
    st.session_state.setdefault("last_bill", None)
    st.session_state.setdefault("pre_restore_snapshot", None)
    st.session_state.setdefault("restore_nonce", 0)
    st.session_state.setdefault("stock_status_banner", None)


def _reset_workspace_session() -> None:
    _init_session()
    st.session_state["auth_shop_id"] = None
    st.session_state["auth_role"] = None
    st.session_state["auth_worker_id"] = None
    st.session_state["cart"] = []
    st.session_state["last_bill"] = None


def _safe_rerun() -> None:
    try:
        st.rerun()
    except RuntimeError:
        pass


def _render_demo_badge() -> None:
    badge_fn = getattr(st, "badge", None)
    if callable(badge_fn):
        badge_fn("DEMO")
    else:
        st.caption("[DEMO]")


def _render_period_selector() -> str:
    options = ["Today", "Last 7 Days", "All Time"]
    seg_fn = getattr(st, "segmented_control", None)
    if callable(seg_fn):
        val = seg_fn("Summary Period", options, default="All Time", key="counter_period_seg")
        return val if val in options else "All Time"
    return st.radio("Summary Period", options, index=2, horizontal=True, key="counter_period_radio")


def _render_quick_help() -> None:
    with st.expander("❓ Quick Help Guide (Pure Python — Viva Note: AI Video Walkthrough is in Future Scope)"):
        st.markdown(
            "1. **Catalog:** Filter by Today / 7 Days / All Time; sign in as Owner to view buy price & profit.\n"
            "2. **POS:** Add multiple items to cart, choose Cash / UPI / Split, save a HOLD, or confirm a full bill refund.\n"
            "3. **Stockroom:** Add/restock SKUs, type custom categories, attach photos afterward, and see live add/update status.\n"
            "4. **Backup:** Download JSON regularly and keep a copy outside the app; cloud-local files may reset."
        )


def _printable_document(title: str, body: str, page_size: str = "A4") -> str:
    """Build a self-contained browser-print document for the embedded print panel."""
    safe_title = html_escape(str(title))
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe_title}</title>
<style>
*{{box-sizing:border-box}} body{{font-family:Arial,sans-serif;color:#17212b;margin:0;padding:14px;background:#fff}}
.toolbar{{display:flex;justify-content:flex-end;margin-bottom:12px}} button{{border:0;border-radius:7px;padding:10px 16px;background:#183b56;color:white;font-weight:700;font-size:14px;cursor:pointer}}
.paper{{max-width:980px;margin:0 auto}} h1{{font-size:22px;margin:0 0 6px}} .muted{{color:#52616d;font-size:12px;margin-bottom:14px}}
table{{border-collapse:collapse;width:100%;font-size:12px}} th,td{{border:1px solid #cbd5df;padding:7px;text-align:left;vertical-align:top}} th{{background:#183b56;color:white}}
.total{{font-size:17px;font-weight:700;margin-top:14px;text-align:right}}
@media print{{@page{{size:{page_size};margin:12mm}} body{{padding:0}} .toolbar{{display:none!important}} .paper{{max-width:none}} table{{page-break-inside:auto}} tr{{page-break-inside:avoid;page-break-after:auto}} thead{{display:table-header-group}}}}
</style></head><body><div class="toolbar"><button type="button" onclick="window.print()">🖨️ Print</button></div><main class="paper">{body}</main></body></html>"""


def _receipt_print_html(shop_name: str, contact: str, bill: Dict[str, Any]) -> str:
    rows = []
    for item in bill.get("items", []) if isinstance(bill.get("items", []), list) else []:
        qty = _safe_int(item.get("qty"))
        rate = _safe_float(item.get("sell_price"))
        rows.append(
            "<tr><td>" + html_escape(str(item.get("name", "Product"))) + "</td>"
            + f"<td>{qty}</td><td>₹{rate:.2f}</td><td>₹{qty * rate:.2f}</td></tr>"
        )
    body = (
        f"<h1>{html_escape(str(shop_name))}</h1>"
        + (f"<div class='muted'>{html_escape(str(contact))}</div>" if contact else "")
        + f"<p><b>Bill:</b> {html_escape(str(bill.get('bill_id', '')))} &nbsp; <b>Date:</b> {html_escape(str(bill.get('timestamp', '')))}</p>"
        + f"<p><b>Customer:</b> {html_escape(str(bill.get('customer', 'Walk-in')))} &nbsp; <b>Payment:</b> {html_escape(str(bill.get('payment_mode', 'Cash')))}</p>"
        + "<table><thead><tr><th>Item</th><th>Qty</th><th>Rate</th><th>Amount</th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table>"
        + f"<div class='total'>Total: ₹{_safe_float(bill.get('total')):.2f}</div>"
        + "<p style='text-align:center;margin-top:28px'>Thank you! Visit again.</p>"
    )
    return _printable_document("Customer Receipt", body, "A5")


def _sales_report_print_html(bills: List[Dict[str, Any]], is_owner: bool, shop_name: str, period: str) -> str:
    valid = [b for b in bills if str(b.get("status", "PAID")).upper() not in {"VOID", "CANCELLED"}]
    net_sales = sum(max(0.0, _safe_float(b.get("total")) - _safe_float(b.get("refund_total"))) for b in valid)
    headers = ["Bill Number", "Date & Time", "Customer", "Payment", "Net Amount", "Status"]
    if is_owner:
        headers += ["Profit (known costs)", "Cost Review"]
    head = "".join(f"<th>{html_escape(h)}</th>" for h in headers)
    rows = []
    for bill in sorted(valid, key=lambda x: str(x.get("timestamp", "")), reverse=True):
        cells = [
            str(bill.get("bill_id", "")), str(bill.get("timestamp", "")),
            str(bill.get("customer") or "Walk-in Customer"), str(bill.get("payment_mode", "Cash")),
            f"₹{max(0.0, _safe_float(bill.get('total')) - _safe_float(bill.get('refund_total'))):.2f}",
            str(bill.get("status", "PAID")),
        ]
        if is_owner:
            cells += [
                f"₹{_safe_float(bill.get('profit')) - _safe_float(bill.get('profit_refund')):.2f}",
                "Pending" if _bill_cost_review_pending(bill) else "Complete",
            ]
        rows.append("<tr>" + "".join(f"<td>{html_escape(value)}</td>" for value in cells) + "</tr>")
    body = (
        f"<h1>{html_escape(str(shop_name))} — Sales Report</h1>"
        + f"<div class='muted'>Period: {html_escape(str(period))} | Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} | Completed bills: {len(valid)}</div>"
        + f"<div class='total' style='text-align:left;margin:0 0 12px'>Recorded net sales: ₹{net_sales:.2f} &nbsp; | &nbsp; Average bill: ₹{(net_sales / len(valid) if valid else 0.0):.2f}</div>"
        + "<table><thead><tr>" + head + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
        + "<p class='muted'>Completed bills only; amounts are net of recorded refunds. Worker reports do not include owner-only profit details.</p>"
    )
    return _printable_document("Sales Report", body, "A4 landscape")


def _render_receipt_card(shop_name: str, contact: str, lb: Dict[str, Any]) -> None:
    with st.container(border=True):
        st.markdown("### 🖨️ Customer Receipt")
        lines = [
            f"{shop_name}  {contact}".strip(),
            "-" * 42,
            f"Bill No  : {lb.get('bill_id', '')}",
            f"Time     : {lb.get('timestamp', '')}",
            f"Customer : {lb.get('customer', 'Walk-in')}",
            "-" * 42,
        ]
        for it in lb.get("items", []):
            qty_i = _safe_int(it.get("qty"))
            price_f = _safe_float(it.get("sell_price"))
            lines.append(f"{it.get('name')} ({qty_i}) = {format_currency(qty_i * price_f)}")
        lines.extend([
            "-" * 42,
            f"TOTAL    : {format_currency(_safe_float(lb.get('total')))}",
            f"Mode     : {lb.get('payment_mode', 'Cash')}",
            "Thank You! Visit Again",
        ])
        st.code("\n".join(lines), language="text")


def _render_login(lang: str) -> None:
    data = _load_store()
    demo_rec = _get_shop_record(data, "demo_shop")

    top_l, top_r = st.columns([4, 1])
    with top_l:
        st.title(f"🏪 {get_text(lang, 'title')}")
        st.caption(get_text(lang, "subtitle"))
    with top_r:
        lang_choice = st.selectbox(
            "Language",
            options=list(SUPPORTED_LANGUAGES),
            index=list(SUPPORTED_LANGUAGES).index(lang) if lang in SUPPORTED_LANGUAGES else 0,
            format_func=lambda code: LANGUAGE_LABELS.get(code, code),
            key="login_lang_select",
        )
        if lang_choice != lang:
            st.session_state["lang"] = lang_choice
            _safe_rerun()

    if st.button(
        f"🚀 {get_text(lang, 'demo_cta')} (Chandralekha General Store)",
        type="primary",
        use_container_width=True,
        key="enter_demo_btn",
    ):
        with shop_lock("demo_shop"):
            fresh_data = _load_store()
            ok, msg = save_all_data(fresh_data)
            if not ok:
                st.error(msg)
                return
        st.session_state["auth_shop_id"] = "demo_shop"
        st.session_state["auth_role"] = "user"
        st.session_state["auth_worker_id"] = "worker_1"
        st.session_state["cart"] = []
        st.session_state["last_bill"] = None
        _safe_rerun()

    col_login, col_reg = st.columns(2)
    with col_login:
        with st.container(border=True):
            st.subheader(f"🔐 {get_text(lang, 'owner_login')}")
            st.caption("Demo Owner: demo_shop / owner123 · Worker: worker_1 / demo123")
            with st.form("login_form"):
                shop_id_in = st.text_input(get_text(lang, "user_id"), value="demo_shop")
                role_choice = st.selectbox("Sign in as", ["Shop Owner", "Scoped Worker"])
                worker_id_in = st.text_input("Worker ID (for Worker sign-in)", value="worker_1")
                secret_in = st.text_input(get_text(lang, "password"), type="password")
                submitted = st.form_submit_button("Open My Private Shop", type="primary", use_container_width=True)
                if submitted:
                    role_key = "owner" if role_choice == "Shop Owner" else "user"
                    ok, msg, sid, wid = authenticate_shop_session(
                        data, shop_id_in, role_key, secret_in, worker_id_in
                    )
                    if not ok or not sid:
                        st.error(msg)
                    else:
                        # Persist demo seed/migrations and initialise the cloud JSONB row
                        # before allowing the signed-in user to perform shop operations.
                        saved, save_msg = save_all_data(data)
                        if not saved:
                            st.error(f"Login could not initialise/save shop data: {save_msg}")
                            return
                        st.session_state["auth_shop_id"] = sid
                        st.session_state["auth_role"] = role_key
                        st.session_state["auth_worker_id"] = wid
                        st.session_state["cart"] = []
                        st.session_state["last_bill"] = None
                        _safe_rerun()

    with col_reg:
        with st.container(border=True):
            st.subheader("📝 Create Private Shop Account")
            with st.form("register_form"):
                shop_name = st.text_input("Shop Name", value="Vijayanagara Kirani Store")
                contact = st.text_input("Phone or Gmail", value="9876543210")
                new_shop_id = normalize_shop_id(st.text_input("Choose Unique User ID", value="vijay_store"))
                owner_pw = st.text_input("Owner Password (4+ chars)", type="password")
                worker_pw = st.text_input("Worker PIN / Password (optional)", type="password")
                reg_submit = st.form_submit_button("Register Private Workspace", use_container_width=True)
                if reg_submit:
                    if not new_shop_id or len(owner_pw) < 4:
                        st.warning("Provide a valid Shop ID and an Owner password of at least 4 characters.")
                    else:
                        with shop_lock(new_shop_id):
                            cur_data = _load_store()
                            if new_shop_id in cur_data["shops"] or new_shop_id in cur_data["users"]:
                                st.error("That Shop ID already exists.")
                            else:
                                pin_secret = worker_pw if worker_pw else owner_pw
                                rec = {
                                    "shop_id": new_shop_id,
                                    "shop_name": shop_name.strip() or new_shop_id,
                                    "contact": contact.strip(),
                                    "owner_password": hash_secret(owner_pw),
                                    "user_password": hash_secret(pin_secret),
                                    "password": hash_secret(pin_secret),
                                    "workers": {
                                        "worker_1": {
                                            "label": "Counter Staff 1",
                                            "pin_hash": hash_secret(pin_secret),
                                            "active": True,
                                        }
                                    },
                                    "products": [],
                                    "bills": [],
                                    "holds": [],
                                    "returns": [],
                                    "promos": [],
                                    "is_demo": False,
                                }
                                cur_data["shops"][new_shop_id] = rec
                                cur_data["users"][new_shop_id] = rec
                                ok, msg = save_all_data(cur_data)
                                if not ok:
                                    st.error(msg)
                                else:
                                    st.session_state["auth_shop_id"] = new_shop_id
                                    st.session_state["auth_role"] = "owner"
                                    st.session_state["auth_worker_id"] = None
                                    st.session_state["cart"] = []
                                    st.session_state["last_bill"] = None
                                    _safe_rerun()

    with st.expander("💾 Backup / Restore JSON (Before Cloud Reboot)"):
        if demo_rec is not None:
            backup_str = _build_backup_bundle("demo_shop", demo_rec, lang)
            st.download_button(
                f"⬇️ {get_text(lang, 'backup_json')}",
                data=backup_str.encode("utf-8"),
                file_name="demo_shop_backup.json",
                mime="application/json",
                key="login_backup_json",
            )
            uploaded = st.file_uploader(
                get_text(lang, "restore_json"),
                type=["json"],
                key=f"login_restore_{st.session_state['restore_nonce']}",
            )
            if uploaded is not None:
                valid, msg, restored_rec = _validate_and_restore_backup(uploaded.getvalue(), "demo_shop")
                if not valid or restored_rec is None:
                    st.error(msg)
                elif st.button("Apply Verified Restore to demo_shop", key="login_apply_restore"):
                    with shop_lock("demo_shop"):
                        cur_data = _load_store()
                        cur_shop = _get_shop_record(cur_data, "demo_shop")
                        if cur_shop is not None:
                            st.session_state["pre_restore_snapshot"] = json.loads(json.dumps(cur_shop))
                            cur_data["shops"]["demo_shop"] = restored_rec
                            cur_data["users"]["demo_shop"] = restored_rec
                            ok, save_msg = save_all_data(cur_data)
                            if ok:
                                st.session_state["restore_nonce"] = _safe_int(st.session_state.get("restore_nonce")) + 1
                                st.success("Backup restored into demo_shop.")
                                _safe_rerun()
                            else:
                                st.error(save_msg)


def main() -> None:
    st.set_page_config(page_title="SmartShop Manager v2", layout="wide")
    _init_session()
    with st.sidebar:
        current_lang = str(st.session_state.get("lang") or "en")
        lang_choice = st.selectbox(
            "Language / ಭಾಷೆ / भाषा",
            options=list(SUPPORTED_LANGUAGES),
            index=list(SUPPORTED_LANGUAGES).index(current_lang) if current_lang in SUPPORTED_LANGUAGES else 0,
            format_func=lambda code: LANGUAGE_LABELS.get(code, code),
            key="sidebar_lang_select",
        )
        st.session_state["lang"] = lang_choice
        lang = lang_choice

        auth_shop_id = st.session_state.get("auth_shop_id")
        if auth_shop_id:
            shop_id = str(auth_shop_id)
            role = str(st.session_state.get("auth_role") or "user")
            is_owner = role == "owner"
            st.caption(role_badge(role, st.session_state.get("auth_worker_id")))
            data = _load_store()
            shop_rec = _get_shop_record(data, shop_id)

            if is_owner and shop_rec is not None:
                with st.expander("👥 Worker Accounts", expanded=False):
                    workers = shop_rec.setdefault("workers", {})
                    st.caption("Create or deactivate staff sign-in IDs for this shop.")
                    with st.form("create_worker_account_form", clear_on_submit=True):
                        new_wid = st.text_input("Worker ID", placeholder="e.g. cashier_2")
                        new_wlabel = st.text_input("Worker name / label", placeholder="Counter Staff 2")
                        new_wpass = st.text_input("Temporary password / PIN", type="password")
                        invite_phone = st.text_input("Worker WhatsApp number (optional)", placeholder="10-digit number or country code")
                        invite_email = st.text_input("Worker email address (optional)", placeholder="worker@example.com")
                        add_worker = st.form_submit_button("Create Worker Account", use_container_width=True)
                    if add_worker:
                        normalized = re.sub(r"[^a-z0-9_]+", "_", (new_wid or "").strip().lower()).strip("_")
                        digits = re.sub(r"\D", "", invite_phone or "")
                        if not normalized or not new_wpass or len(new_wpass) < 4:
                            st.error("Enter a Worker ID and a password/PIN of at least 4 characters.")
                        elif invite_phone.strip() and (len(digits) < 10 or len(digits) > 15):
                            st.error("Enter a valid WhatsApp number, including country code if needed.")
                        elif invite_email.strip() and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", invite_email.strip()):
                            st.error("Enter a valid email address or leave it blank.")
                        elif normalized == "owner" or normalized in workers:
                            st.error("That Worker ID already exists or is reserved.")
                        else:
                            with shop_lock(shop_id):
                                fresh = _load_store()
                                rec = _get_shop_record(fresh, shop_id)
                                rec.setdefault("workers", {})[normalized] = {"label": (new_wlabel.strip() or normalized), "pin_hash": hash_secret(new_wpass), "active": True}
                                ok, msg = save_all_data(fresh)
                            if ok:
                                st.session_state["pending_worker_invite"] = {
                                    "worker_id": normalized,
                                    "worker_label": (new_wlabel.strip() or normalized),
                                    "phone": digits,
                                    "email": invite_email.strip(),
                                    "shop_name": str(rec.get("shop_name", shop_id)),
                                    "shop_id": shop_id,
                                    "app_url": "https://digital-inventory-sales-system-v2-jrpyfugu862qtfz9xzvuef.streamlit.app/",
                                }
                                st.success(f"Worker '{normalized}' created successfully.")
                                _safe_rerun()
                            else:
                                st.error(msg)
                    pending_invite = st.session_state.get("pending_worker_invite")
                    if isinstance(pending_invite, dict) and pending_invite.get("shop_id") == shop_id:
                        invite_message = (
                            f"Hello {pending_invite.get('worker_label', 'there')}, you have been invited to join "
                            f"{pending_invite.get('shop_name', 'our shop')} on SmartShop Manager.\n"
                            f"Shop ID: {shop_id}\nWorker ID: {pending_invite.get('worker_id')}\n"
                            f"Open: {pending_invite.get('app_url')}\n"
                            "Please contact the shop owner privately for your temporary password/PIN."
                        )
                        st.info("Worker account is created. Review and send this invitation using WhatsApp.")
                        st.code(invite_message, language="text")
                        phone_digits = str(pending_invite.get("phone", ""))
                        if phone_digits:
                            if len(phone_digits) == 10:
                                phone_digits = "91" + phone_digits
                            wa_url = "https://wa.me/" + phone_digits + "?text=" + quote(invite_message, safe="")
                            st.link_button("Prepare WhatsApp Invitation", wa_url, use_container_width=True)
                        else:
                            st.caption("No WhatsApp number was entered.")
                        email_address = str(pending_invite.get("email", "")).strip()
                        if email_address:
                            mail_subject = quote("SmartShop Manager — Worker Invitation", safe="")
                            mail_body = quote(invite_message, safe="")
                            st.link_button("Prepare Email Invitation", f"mailto:{email_address}?subject={mail_subject}&body={mail_body}", use_container_width=True)
                        if not phone_digits and not email_address:
                            st.caption("No contact details were entered. Copy the invitation above and share it manually.")
                        if st.button("Dismiss invitation preview", key="dismiss_worker_invite"):
                            st.session_state.pop("pending_worker_invite", None)
                            _safe_rerun()
                    for wid, worker in list(workers.items()):
                        c1, c2 = st.columns([3, 1])
                        c1.write(f"**{wid}** · {worker.get('label', 'Worker')} · {'Active' if worker.get('active', True) else 'Inactive'}")
                        if c2.button("Deactivate" if worker.get("active", True) else "Activate", key=f"toggle_worker_{wid}"):
                            with shop_lock(shop_id):
                                fresh = _load_store()
                                rec = _get_shop_record(fresh, shop_id)
                                rec["workers"][wid]["active"] = not rec["workers"][wid].get("active", True)
                                ok, msg = save_all_data(fresh)
                            if ok:
                                _safe_rerun()
                            else:
                                st.error(msg)

            if shop_id == "demo_shop":
                _render_demo_badge()
                if st.button("Reset Demo State", use_container_width=True, key="sidebar_reset_demo"):
                    with shop_lock("demo_shop"):
                        fresh = reset_demo_shop_data(_load_store())
                        ok, msg = save_all_data(fresh)
                        if ok:
                            st.session_state["cart"] = []
                            st.session_state["last_bill"] = None
                            st.session_state["stock_status_banner"] = ("info", "Demo state reset.")
                            _safe_rerun()
                        else:
                            st.error(msg)

            if is_owner and shop_rec is not None:
                st.subheader("💾 Data Safety")
                backup_str = _build_backup_bundle(shop_id, shop_rec, lang)
                st.download_button(
                    get_text(lang, "backup_json"),
                    data=backup_str.encode("utf-8"),
                    file_name=f"{shop_id}_backup.json",
                    mime="application/json",
                    use_container_width=True,
                    key="sidebar_backup_json",
                )
                uploaded = st.file_uploader(
                    get_text(lang, "restore_json"),
                    type=["json"],
                    key=f"restore_uploader_{st.session_state.get('restore_nonce', 0)}",
                )
                if uploaded is not None:
                    valid, msg, restored_rec = _validate_and_restore_backup(uploaded.getvalue(), shop_id)
                    if not valid or restored_rec is None:
                        st.error(msg)
                    elif st.button("Apply Verified Restore", use_container_width=True, key="sidebar_restore"):
                        with shop_lock(shop_id):
                            cur_data = _load_store()
                            cur_shop = _get_shop_record(cur_data, shop_id)
                            if cur_shop is not None:
                                st.session_state["pre_restore_snapshot"] = json.loads(json.dumps(cur_shop))
                                cur_data["shops"][shop_id] = restored_rec
                                cur_data["users"][shop_id] = restored_rec
                                ok, save_msg = save_all_data(cur_data)
                                if ok:
                                    st.session_state["cart"] = []
                                    st.session_state["last_bill"] = None
                                    st.session_state["restore_nonce"] = (
                                        _safe_int(st.session_state.get("restore_nonce")) + 1
                                    )
                                    st.success("Backup restored.")
                                    _safe_rerun()
                                else:
                                    st.error(save_msg)

                if st.session_state.get("pre_restore_snapshot") is not None:
                    if st.button("Undo Last Restore", use_container_width=True, key="sidebar_undo_restore"):
                        snap = st.session_state["pre_restore_snapshot"]
                        with shop_lock(shop_id):
                            cur_data = _load_store()
                            cur_data["shops"][shop_id] = snap
                            cur_data["users"][shop_id] = snap
                            ok, save_msg = save_all_data(cur_data)
                            if ok:
                                st.session_state["pre_restore_snapshot"] = None
                                st.session_state["cart"] = []
                                st.session_state["last_bill"] = None
                                st.success("Reverted to pre-restore snapshot.")
                                _safe_rerun()
                            else:
                                st.error(save_msg)

            if st.button(get_text(lang, "logout"), use_container_width=True, key="sidebar_logout"):
                _reset_workspace_session()
                _safe_rerun()

    lang = str(st.session_state.get("lang") or "en")
    if not st.session_state.get("auth_shop_id"):
        _render_login(lang)
        return

    shop_id = str(st.session_state["auth_shop_id"])
    role = str(st.session_state.get("auth_role") or "user")
    is_owner = role == "owner"

    # Refresh the signed-in view periodically so another device's saved changes
    # become visible without requiring a manual browser reload.
    if st_autorefresh is not None:
        try:
            st_autorefresh(interval=10000, limit=None, key=f"smartshop_live_refresh_{shop_id}")
        except Exception:
            st.caption("Automatic refresh is unavailable in this environment. Use the browser refresh to load the latest data.")
    else:
        st.caption("Automatic refresh add-on is unavailable. Core billing and inventory remain available; refresh the browser to see other users' latest changes.")
    data = _load_store()
    shop_rec = _get_shop_record(data, shop_id)
    if shop_rec is None:
        st.error("Workspace record not found.")
        return

    products: List[Dict[str, Any]] = shop_rec["products"]
    bills: List[Dict[str, Any]] = shop_rec["bills"]
    holds: List[Dict[str, Any]] = shop_rec["holds"]
    promos: List[Dict[str, Any]] = shop_rec["promos"]

    st.title(f"🏷️ {shop_rec.get('shop_name', shop_id)} ({shop_id})")
    st.caption(role_badge(role, st.session_state.get("auth_worker_id")))
    st.caption(f"Data storage: {storage_status()}")
    if storage_warning():
        st.warning("Cloud storage is not active. The app is continuing in local demo mode so billing and inventory remain usable. Data entered in this fallback may not survive a hosted restart. Configure and test Supabase before relying on cloud persistence.")

    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        get_text(lang, "tab_counter"),
        get_text(lang, "tab_billing"),
        get_text(lang, "tab_shelves"),
        get_text(lang, "tab_promo"),
        "📊 Reports",
    ])

    with tab1:
        period = _render_period_selector()
        today_str = date.today().isoformat()
        filtered_bills = []
        for b in bills:
            if str(b.get("status", "PAID")).upper() in {"VOID", "CANCELLED"}:
                continue
            ts = str(b.get("timestamp", ""))[:10]
            if period == "Today" and ts != today_str:
                continue
            if period == "Last 7 Days":
                try:
                    if (date.today() - date.fromisoformat(ts)).days > 7:
                        continue
                except ValueError:
                    continue
            filtered_bills.append(b)

        total_rev = sum(max(0.0, _safe_float(b.get("total")) - _safe_float(b.get("refund_total"))) for b in filtered_bills)
        total_prof = sum((_safe_float(b.get("profit")) - _safe_float(b.get("profit_refund"))) for b in filtered_bills)
        cash_sum, upi_sum, split_sum = payment_split_summary(filtered_bills)

        out_of_stock = [p for p in products if _safe_int(p.get("stock")) <= 0]
        low_items = [
            p for p in products if _safe_int(p.get("stock")) <= _safe_int(p.get("min_limit"), 5)
        ]
        expiring_soon = []
        expired_items = []
        saved_value = 0.0
        for p in products:
            val = _safe_float(p.get("sell_price")) * _safe_int(p.get("stock"))
            saved_value += val
            dl = _days_left(str(p.get("expiry", "")))
            if dl is None:
                continue
            if dl < 0:
                expired_items.append((p, dl))
            elif dl <= 30:
                expiring_soon.append((p, dl))

        c1, c2, c3, c4 = st.columns(4)
        c1.metric(get_text(lang, "rev"), format_currency(total_rev))
        c1.caption(
            f"Cash: {format_currency(cash_sum)} | UPI: {format_currency(upi_sum)} | "
            f"Split: {format_currency(split_sum)} (recorded payments before refunds)"
        )
        if is_owner:
            c2.metric("Gross Profit (known costs)", format_currency(total_prof))
            pending_cost_bills = sum(1 for b in filtered_bills if _bill_cost_review_pending(b))
            if pending_cost_bills:
                c2.caption(f"Purchase-cost review pending in {pending_cost_bills} bill(s); these items are excluded from profit.")
        else:
            c2.metric("Bills Count", str(len(filtered_bills)))
        c3.metric(get_text(lang, "saved"), format_currency(saved_value))
        c3.caption(f"{len(expiring_soon) + len(expired_items)} expiry alerts")
        c4.metric(get_text(lang, "low"), f"{len(low_items)} Items")
        c4.caption(f"Out of stock: {len(out_of_stock)}")

        if out_of_stock or low_items:
            with st.container(border=True):
                if out_of_stock:
                    names = ", ".join(f"{p.get('id')} {p.get('name')}" for p in out_of_stock)
                    st.error(f"🔴 Out of Stock: {names}")
                low_only = [p for p in low_items if _safe_int(p.get("stock")) > 0]
                if low_only:
                    names = ", ".join(
                        f"{p.get('id')} {p.get('name')} ({_safe_int(p.get('stock'))})" for p in low_only
                    )
                    st.warning(f"🟠 Low Stock: {names}")

        st.subheader("⏳ Expiry Buckets")
        ec1, ec2 = st.columns(2)
        with ec1:
            with st.container(border=True):
                st.write(f"🟡 Expiring Soon (0-30d): {len(expiring_soon)}")
                for p, dl in expiring_soon[:8]:
                    st.caption(f"{p.get('id')} · {p.get('name')} ({dl}d left)")
        with ec2:
            with st.container(border=True):
                st.write(f"🔴 Expired: {len(expired_items)}")
                for p, dl in expired_items[:8]:
                    st.caption(f"{p.get('id')} · {p.get('name')} ({abs(dl)}d overdue)")

        st.subheader("🛒 Visual Price Catalog")
        view_mode = st.radio("Display", ["Cards", "List"], horizontal=True, key="catalog_view_mode")
        show_badges = False
        if view_mode == "Cards":
            show_badges = st.checkbox("Show color badges on cards", value=False, key="catalog_show_badges")
        query = (
            st.text_input("Search Visual Price Catalog", placeholder="Brand, product, or SKU...", key="counter_search")
            .strip()
            .lower()
        )
        matching = [
            p
            for p in products
            if _search_product_match(query, p)
        ]
        if view_mode == "List":
            rows = []
            for p in matching:
                row = {
                    "ID": p.get("id"),
                    "Brand": p.get("brand"),
                    "Name": p.get("name"),
                    "Category": p.get("category"),
                    "Stock": _safe_int(p.get("stock")),
                    "Sell": _safe_float(p.get("sell_price")),
                    "Expiry": p.get("expiry", ""),
                    "Photo": "Yes" if p.get("image_b64") else "No",
                }
                if is_owner:
                    row["Buy"] = _safe_float(p.get("buy_price"))
                rows.append(row)
            st.dataframe(rows, use_container_width=True, hide_index=True)
        else:
            cols = st.columns(3)
            for idx, p in enumerate(matching):
                stock_val = _safe_int(p.get("stock"))
                min_val = _safe_int(p.get("min_limit"), 5)
                unit_str = str(p.get("unit") or "unit")
                dl = _days_left(str(p.get("expiry", "")))
                status_txt = stock_status_label(stock_val, min_val, dl)
                with cols[idx % 3]:
                    with st.container(border=True):
                        img_bytes = _product_photo_bytes(p, allow_badge=show_badges)
                        if img_bytes:
                            st.image(img_bytes, use_container_width=True)
                        st.markdown(f"**📦 {p.get('name')}** (`{p.get('id')}`)")
                        st.caption(f"*{p.get('brand')}* — {p.get('category')}")
                        st.markdown(f"### {format_unit_price(_safe_float(p.get('sell_price')), unit_str)}")
                        st.write(f"Stock: *{stock_val} {unit_str}*")
                        st.caption(status_txt)

        _render_quick_help()

    with tab2:
        col_pick, col_cart = st.columns([3, 2])
        with col_pick:
            with st.container(border=True):
                st.subheader("🧾 Multi-Item POS Cart")
                if not products:
                    st.info("No products in stockroom yet.")
                else:
                    sku_map = {
                        f"[{p.get('id')}] {p.get('brand')} - {p.get('name')} "
                        f"({format_currency(_safe_float(p.get('sell_price')))} | "
                        f"{_safe_int(p.get('stock'))} {p.get('unit', 'unit')})": p
                        for p in products
                    }
                    chosen_label = st.selectbox("Select Product", list(sku_map.keys()), key="pos_product_select")
                    chosen = sku_map[chosen_label]
                    avail = max(0, _safe_int(chosen.get("stock")))
                    qty = st.number_input("Quantity", min_value=1, max_value=max(1, avail), value=1, key="pos_qty")
                    if st.button("➕ Add to Bill Cart", disabled=(avail <= 0), key="pos_add_cart"):
                        if qty > avail:
                            st.warning(f"Only {avail} units available.")
                        else:
                            cart = list(st.session_state.get("cart") or [])
                            existing = next((c for c in cart if c["id"] == chosen["id"]), None)
                            if existing:
                                new_q = existing["qty"] + int(qty)
                                if new_q > avail:
                                    st.warning(f"Cart + stock exceeds available ({avail}).")
                                else:
                                    existing["qty"] = new_q
                            else:
                                cart.append({
                                    "id": chosen["id"],
                                    "name": chosen["name"],
                                    "qty": int(qty),
                                    "sell_price": _safe_float(chosen.get("sell_price")),
                                    "buy_price": _safe_float(chosen.get("buy_price")),
                                })
                            st.session_state["cart"] = cart
                            _safe_rerun()

        with col_cart:
            with st.container(border=True):
                st.subheader("🛒 Active Cart")
                cart = list(st.session_state.get("cart") or [])
                if not cart:
                    st.caption("Cart is empty.")
                else:
                    subtotal = 0.0
                    cart_changed = False
                    for cart_index, item in enumerate(cart):
                        line = item["qty"] * item["sell_price"]
                        subtotal += line
                        available_now = next((max(0, _safe_int(p.get("stock"))) for p in products if str(p.get("id")) == str(item.get("id"))), 0)
                        cart_cols = st.columns([4, 1, 1])
                        cart_cols[0].write(f"**{item['name']}** · {format_currency(line)}")
                        new_qty = cart_cols[1].number_input(
                            "Qty", min_value=1, max_value=max(1, _safe_int(item.get("qty")), available_now),
                            value=max(1, _safe_int(item.get("qty"), 1)), step=1,
                            key=f"cart_qty_{item.get('id')}",
                        )
                        if int(new_qty) != _safe_int(item.get("qty")):
                            item["qty"] = int(new_qty)
                            cart_changed = True
                        if cart_cols[2].button("Remove", key=f"cart_remove_{item.get('id')}"):
                            cart.pop(cart_index)
                            cart_changed = True
                            break
                    if cart_changed:
                        st.session_state["cart"] = cart
                        _safe_rerun()
                    subtotal = sum(_safe_int(item.get("qty")) * _safe_float(item.get("sell_price")) for item in cart)
                    st.markdown(f"### Total: {format_currency(subtotal)}")
                    cust_name = st.text_input("Customer Name", value="Walk-in", key="pos_cust_name")
                    cust_phone = st.text_input("Phone / WhatsApp (optional)", key="pos_cust_phone")
                    pay_mode = st.selectbox("Payment Mode", ["Cash", "UPI", "Split"], key="pos_pay_mode")
                    cash_given = 0.0
                    upi_part = 0.0
                    if pay_mode == "Cash":
                        cash_given = st.number_input(
                            "Cash Received", min_value=0.0, value=float(subtotal),
                            step=10.0, key="pos_cash_received",
                        )
                        if cash_given < subtotal:
                            st.warning("Cash received is less than the bill total. The bill cannot be completed yet.")
                        else:
                            st.caption(f"Change to return: {format_currency(cash_given - subtotal)}")
                    elif pay_mode == "UPI":
                        upi_part = float(subtotal)
                        st.caption(f"Collect by UPI: {format_currency(upi_part)}")
                    else:
                        previous_split_cash = _safe_float(st.session_state.get("pos_split_cash", 0.0))
                        if previous_split_cash > subtotal:
                            st.session_state["pos_split_cash"] = float(subtotal)
                        cash_given = st.number_input(
                            "Cash Portion", min_value=0.0, max_value=float(subtotal),
                            value=min(previous_split_cash, float(subtotal)),
                            step=10.0, key="pos_split_cash",
                        )
                        upi_part = max(0.0, float(subtotal) - float(cash_given))
                        st.caption(
                            f"Cash: {format_currency(cash_given)} | "
                            f"UPI balance: {format_currency(upi_part)}"
                        )

                    b_col1, b_col2, b_col3 = st.columns(3)
                    payment_valid = pay_mode != "Cash" or cash_given >= subtotal
                    if b_col1.button("Complete Bill", type="primary", use_container_width=True, key="pos_complete", disabled=not payment_valid):
                        # The database function locks the current cloud record, checks live stock,
                        # and writes the bill plus all stock deductions in one transaction.
                        bill_id = "B" + uuid.uuid4().hex[:10].upper()
                        bill_obj = {
                            "bill_id": bill_id,
                            "timestamp": datetime.now().isoformat(timespec="seconds"),
                            "customer": cust_name.strip() or "Walk-in",
                            "phone": cust_phone.strip(),
                            "payment_mode": pay_mode,
                            "cash_amount": round(float(subtotal if pay_mode == "Cash" else cash_given), 2),
                            "upi_amount": round(float(upi_part), 2),
                            "items": list(cart),
                            "total": round(subtotal, 2),
                            "profit": 0.0,
                            "status": "PAID",
                            "returned_qty": {},
                        }
                        ok, msg, saved_bill = commit_sale(shop_id, bill_obj)
                        if ok and saved_bill:
                            st.session_state["last_bill"] = saved_bill
                            st.session_state["cart"] = []
                            st.success(f"Bill {saved_bill.get('bill_id', bill_id)} saved and stock updated.")
                            _safe_rerun()
                        else:
                            st.error(msg)

                    if b_col2.button("Save HOLD", use_container_width=True, key="pos_hold"):
                        with shop_lock(shop_id):
                            cur_data = _load_store()
                            cur_shop = _get_shop_record(cur_data, shop_id)
                            if cur_shop is not None:
                                hold_numbers = [
                                    int(str(item.get("hold_id", ""))[1:])
                                    for item in cur_shop.get("holds", [])
                                    if str(item.get("hold_id", "")).startswith("H")
                                    and str(item.get("hold_id", ""))[1:].isdigit()
                                ]
                                hold_id = f"H{max(hold_numbers, default=100) + 1}"
                                cur_shop["holds"].append({
                                    "hold_id": hold_id,
                                    "timestamp": datetime.now().isoformat(timespec="seconds"),
                                    "customer": cust_name.strip() or "Walk-in",
                                    "items": list(cart),
                                    "total": round(subtotal, 2),
                                    "status": "HELD",
                                })
                                ok, msg = save_all_data(cur_data)
                                if ok:
                                    st.session_state["cart"] = []
                                    st.success(f"Hold {hold_id} saved.")
                                    _safe_rerun()
                                else:
                                    st.error(msg)

                    if b_col3.button("Clear Cart", use_container_width=True, key="pos_clear_cart"):
                        st.session_state["cart"] = []
                        _safe_rerun()

        last_bill = st.session_state.get("last_bill")
        if not last_bill:
            paid_bills = [b for b in bills if b.get("status") != "VOID"]
            if paid_bills:
                last_bill = paid_bills[-1]
        if last_bill:
            _render_receipt_card(
                str(shop_rec.get("shop_name", shop_id)),
                str(shop_rec.get("contact", "")),
                last_bill,
            )
            lines = [
                f"Bill: {last_bill.get('bill_id')} | {last_bill.get('timestamp')}",
                f"Customer: {last_bill.get('customer')} | Mode: {last_bill.get('payment_mode')}",
                "Items:",
            ]
            for it in last_bill.get("items", []):
                lines.append(f"  - {it.get('name')} x {it.get('qty')} @ {it.get('sell_price')}")
            lines.append(f"TOTAL: {last_bill.get('total')}")
            st.download_button(
                "⬇️ Download Printable Receipt (PDF)",
                data=_receipt_pdf(str(shop_rec.get("shop_name", shop_id)), str(shop_rec.get("contact", "")), last_bill),
                file_name=f"{last_bill.get('bill_id', 'receipt')}.pdf",
                mime="application/pdf",
                key="pos_download_receipt_pdf",
            )
            st.components.v1.html(
                _receipt_print_html(str(shop_rec.get("shop_name", shop_id)), str(shop_rec.get("contact", "")), last_bill),
                height=78, scrolling=False,
            )
            st.caption("The Print button opens your browser's print dialog. Choose a connected printer or Save as PDF.")

        if holds:
            st.subheader("🗂️ Held Pre-Orders")
            for h in list(holds):
                hid = h.get("hold_id")
                with st.container(border=True):
                    c_h1, c_h2, c_h3 = st.columns([4, 1, 1])
                    c_h1.write(
                        f"**{hid}** · {h.get('customer')} · "
                        f"{format_currency(_safe_float(h.get('total')))} · `{h.get('status')}`"
                    )
                    if h.get("status") == "HELD" and c_h2.button("Load", key=f"load_{hid}"):
                        st.session_state["cart"] = list(h.get("items", []))
                        _safe_rerun()
                    if c_h3.button("Cancel", key=f"cancel_hold_{hid}"):
                        with shop_lock(shop_id):
                            cur_data = _load_store()
                            cur_shop = _get_shop_record(cur_data, shop_id)
                            if cur_shop is not None:
                                cur_shop["holds"] = [
                                    x for x in cur_shop.get("holds", []) if x.get("hold_id") != hid
                                ]
                                ok, msg = save_all_data(cur_data)
                                if ok:
                                    st.success(f"Hold {hid} cancelled.")
                                    _safe_rerun()
                                else:
                                    st.error(msg)

        st.divider()
        st.subheader("📜 Bills & Returns History")
        hist_q = (
            st.text_input("Search bill ID / customer / phone / date", key="bill_search")
            .strip()
            .lower()
        )
        shown_bills = [
            b
            for b in reversed(bills)
            if not hist_q
            or hist_q in str(b.get("bill_id", "")).lower()
            or hist_q in str(b.get("customer", "")).lower()
            or hist_q in str(b.get("phone", "")).lower()
            or hist_q in str(b.get("timestamp", "")).lower()
        ]
        for b in shown_bills[:15]:
            bid = b.get("bill_id")
            with st.expander(
                f"{bid} · {b.get('customer')} · {format_currency(_safe_float(b.get('total')))} · "
                f"{b.get('status', 'PAID')}"
            ):
                st.write(f"Time: {b.get('timestamp')} | Mode: {b.get('payment_mode', 'Cash')}")
                if is_owner:
                    st.caption(f"Bill Profit: {format_currency(_safe_float(b.get('profit')))}")
                if str(b.get("status", "PAID")).upper() not in {"VOID", "CANCELLED"}:
                    items_b = b.get("items", [])
                    returned_map = b.get("returned_qty", {}) if isinstance(b.get("returned_qty", {}), dict) else {}
                    returnable = []
                    for idx, item in enumerate(items_b):
                        original_qty = max(0, _safe_int(item.get("qty")))
                        already = max(0, _safe_int(returned_map.get(str(idx), returned_map.get(str(item.get("id")), 0))))
                        remaining = max(0, original_qty - already)
                        if remaining:
                            returnable.append((idx, item, remaining))
                    if returnable:
                        labels = {f"{it.get('name','Product')} · remaining {rem}": (idx, it, rem) for idx, it, rem in returnable}
                        chosen_label = st.selectbox("Select item to return", list(labels), key=f"return_item_{bid}")
                        idx, selected_item, remaining = labels[chosen_label]
                        return_qty = st.number_input("Quantity to return", min_value=1, max_value=remaining, value=1, step=1, key=f"return_qty_{bid}_{idx}")
                        refund_estimate = _safe_int(return_qty) * _safe_float(selected_item.get("sell_price"))
                        st.caption(f"Estimated refund: {format_currency(refund_estimate)}")
                        confirm_return = st.checkbox("I confirm the returned item and refund amount", key=f"confirm_return_{bid}_{idx}")
                        if st.button(f"Process Return · {bid}", key=f"ret_{bid}_{idx}", disabled=not confirm_return):
                            with shop_lock(shop_id):
                                cur_data = _load_store()
                                cur_shop = _get_shop_record(cur_data, shop_id)
                                if cur_shop is not None:
                                    target_b = next((x for x in cur_shop["bills"] if x.get("bill_id") == bid), None)
                                    if target_b and str(target_b.get("status", "PAID")).upper() not in {"VOID", "CANCELLED"}:
                                        target_items = target_b.get("items", [])
                                        if idx < len(target_items):
                                            target_item = target_items[idx]
                                            target_returns = target_b.setdefault("returned_qty", {})
                                            old_qty = max(0, _safe_int(target_returns.get(str(idx), 0)))
                                            max_qty = max(0, _safe_int(target_item.get("qty")))
                                            qty_now = min(_safe_int(return_qty), max_qty - old_qty)
                                            if qty_now > 0:
                                                prod_map = {p.get("id"): p for p in cur_shop["products"]}
                                                prod = prod_map.get(target_item.get("id"))
                                                if prod is not None:
                                                    prod["stock"] = _safe_int(prod.get("stock")) + qty_now
                                                target_returns[str(idx)] = old_qty + qty_now
                                                refund_amount = round(qty_now * _safe_float(target_item.get("sell_price")), 2)
                                                cur_shop["returns"].append({"return_id": f"R{len(cur_shop['returns']) + 1}", "bill_id": bid, "item": target_item.get("name", "Product"), "quantity": qty_now, "timestamp": datetime.now().isoformat(timespec="seconds"), "refund_amount": refund_amount})
                                                all_returned = all(max(0, _safe_int(it.get("qty"))) <= max(0, _safe_int(target_returns.get(str(i), 0))) for i, it in enumerate(target_items))
                                                target_b["status"] = "VOID" if all_returned else "PARTIALLY_RETURNED"
                                                target_b["refund_total"] = round(_safe_float(target_b.get("refund_total")) + refund_amount, 2)
                                                unit_cost = _safe_float(target_item.get("buy_price"))
                                                if not _bill_cost_review_pending(target_b):
                                                    profit_refund = round(qty_now * (_safe_float(target_item.get("sell_price")) - unit_cost), 2)
                                                    target_b["profit_refund"] = round(_safe_float(target_b.get("profit_refund")) + profit_refund, 2)
                                                ok, msg = save_all_data(cur_data)
                                                if ok:
                                                    st.success(f"Return saved. {qty_now} item(s) added back to stock; refund {format_currency(refund_amount)} recorded.")
                                                    _safe_rerun()
                                                else:
                                                    st.error(msg)
                                            else:
                                                st.error("Return quantity is no longer available. Refresh and try again.")
                    else:
                        st.caption("All items on this bill have already been returned.")

    with tab3:
        stock_banner = st.session_state.get("stock_status_banner")
        if isinstance(stock_banner, tuple) and len(stock_banner) == 2:
            b_kind, b_text = stock_banner
            if b_kind == "success":
                st.success(f"✅ {b_text}")
            elif b_kind == "error":
                st.error(f"❌ {b_text}")
            else:
                st.info(b_text)

        with st.container(border=True):
            st.subheader("📥 Add / Restock SKU")
            st.caption("For an existing product, this operation ADDS the entered quantity to current stock. Use Edit Existing SKU below to replace stock or change product details.")
            cat_choice = st.selectbox(
                "Category",
                ["Grocery", "Home Care", "Snacks", "Beverages", "Personal Care", "Custom / Type Own..."],
                key="stock_cat_choice",
            )
            custom_cat = ""
            if cat_choice == "Custom / Type Own...":
                custom_cat = st.text_input(
                    "Type Your Category",
                    placeholder="e.g., Stationery, Toys, Pooja Items",
                    key="stock_custom_cat",
                )
            final_category = (
                (custom_cat.strip() or "General") if cat_choice == "Custom / Type Own..." else cat_choice
            )

            with st.form("stock_form", clear_on_submit=False):
                fc1, fc2 = st.columns(2)
                brand = fc1.text_input("Brand", value="Fortune")
                name = fc2.text_input("Product Name", placeholder="e.g., Biscuit Pack")
                fc3, fc4, fc5 = st.columns(3)
                sell_price = fc3.number_input("Sell Price", min_value=0.5, value=50.0, step=1.0)
                stock_add = fc4.number_input("Stock Qty", min_value=0, value=10, step=1)
                min_limit = fc5.number_input("Low-Stock Limit", min_value=0, value=5, step=1)
                fc6, fc7 = st.columns(2)
                expiry = fc6.text_input(
                    "Expiry (YYYY-MM-DD; optional)",
                    value=(date.today() + timedelta(days=365)).isoformat(),
                )
                buy_price_in = (
                    fc7.number_input("Buy Price (Owner)", min_value=0.0, value=35.0, step=1.0)
                    if is_owner
                    else 0.0
                )
                needs_review = False if is_owner else True
                if not is_owner:
                    st.caption("Purchase cost is hidden from workers. The Owner will review and enter it before profit figures are treated as complete.")
                uploaded_photo = st.file_uploader(
                    "Attach / Replace Photo (JPG/PNG/JFIF)",
                    type=["jpg", "jpeg", "png", "jfif"],
                )
                save_sku = st.form_submit_button("Save to Stockroom", type="primary")
                if save_sku:
                    clean_name = name.strip()
                    if not clean_name:
                        err_txt = "Product NOT added: Product Name is required."
                        st.session_state["stock_status_banner"] = ("error", err_txt)
                        st.warning(err_txt)
                    elif expiry.strip() and _days_left(expiry.strip()) is None:
                        err_txt = "Product NOT saved: enter a valid expiry date as YYYY-MM-DD, or leave it blank."
                        st.session_state["stock_status_banner"] = ("error", err_txt)
                        st.warning(err_txt)
                    else:
                        photo_b64, photo_msg, photo_ok = _prepare_upload_photo(uploaded_photo)
                        if not photo_ok:
                            err_txt = f"Product NOT saved: {photo_msg}"
                            st.session_state["stock_status_banner"] = ("error", err_txt)
                            st.error(err_txt)
                        else:
                            with shop_lock(shop_id):
                                cur_data = _load_store()
                                cur_shop = _get_shop_record(cur_data, shop_id)
                                if cur_shop is None:
                                    st.error("Shop record missing.")
                                else:
                                    same_name = next(
                                        (p for p in cur_shop["products"]
                                         if str(p.get("name", "")).strip().casefold() == clean_name.casefold()),
                                        None,
                                    )
                                    if same_name is not None and str(same_name.get("brand", "")).strip().casefold() != (brand.strip() or "General").casefold():
                                        st.error("A product with this name already exists under a different brand. Use Edit Existing SKU or enter the correct product name to avoid a duplicate.")
                                        existing = None
                                        name_conflict = True
                                    else:
                                        existing = same_name
                                        name_conflict = False
                                    if existing is None and not name_conflict:
                                        new_id = _next_product_id(cur_shop["products"])
                                        rec = {
                                            "id": new_id,
                                            "brand": brand.strip() or "General",
                                            "name": clean_name,
                                            "category": final_category,
                                            "buy_price": round(buy_price_in, 2) if is_owner else 0.0,
                                            "sell_price": round(sell_price, 2),
                                            "stock": int(stock_add),
                                            "min_limit": int(min_limit),
                                            "unit": "unit",
                                            "expiry": expiry.strip(),
                                            "sold_qty": 0,
                                            "needs_cost_review": bool(needs_review),
                                        }
                                        if photo_b64:
                                            rec["image_b64"] = photo_b64
                                        cur_shop["products"].append(rec)
                                        status_msg = (
                                            f"ADDED {new_id} ({clean_name}) · Category: {final_category} · "
                                            f"Stock: {int(stock_add)} · Photo: {'Attached' if photo_b64 else 'None'}"
                                        )
                                    elif existing is not None:
                                        previous_stock = _safe_int(existing.get("stock"))
                                        existing["stock"] = previous_stock + int(stock_add)
                                        if photo_b64:
                                            existing["image_b64"] = photo_b64
                                        status_msg = (
                                            f"RESTOCKED {existing.get('id')} ({existing.get('name')}) · "
                                            f"Stock: {previous_stock} + {int(stock_add)} = {existing['stock']} · "
                                            "Existing prices and product details were kept. Use Edit Existing SKU to change them."
                                        )
                                    if not name_conflict:
                                        ok, msg = save_all_data(cur_data)
                                        if ok:
                                            st.session_state["stock_status_banner"] = ("success", status_msg)
                                            _safe_rerun()
                                        else:
                                            err_txt = f"Product NOT saved: {msg}"
                                            st.session_state["stock_status_banner"] = ("error", err_txt)
                                            st.error(err_txt)

        if products:
            with st.container(border=True):
                st.subheader("✏️ Edit Existing SKU")
                st.caption("Choose a product by SKU. Set Current Stock replaces the quantity; Add Restock Quantity increases it.")
                edit_map = {f"{p.get('id')} — {p.get('name')}": str(p.get("id")) for p in products}
                edit_label = st.selectbox("Product to edit", list(edit_map), key="edit_existing_sku_choice")
                edit_id = edit_map[edit_label]
                edit_product = next((p for p in products if str(p.get("id")) == edit_id), {})
                stock_action = st.selectbox(
                    "Stock operation",
                    ["Keep Current Stock", "Set Current Stock", "Add Restock Quantity"],
                    key=f"edit_stock_action_{edit_id}",
                )
                stock_default = max(0, _safe_int(edit_product.get("stock"))) if stock_action == "Set Current Stock" else 0
                with st.form(f"edit_existing_sku_form_{edit_id}"):
                    e1, e2 = st.columns(2)
                    edit_name = e1.text_input("Product name", value=str(edit_product.get("name", "")), key=f"edit_name_{edit_id}")
                    edit_brand = e2.text_input("Brand", value=str(edit_product.get("brand", "General")), key=f"edit_brand_{edit_id}")
                    e3, e4 = st.columns(2)
                    edit_category = e3.text_input("Category", value=str(edit_product.get("category", "General")), key=f"edit_category_{edit_id}")
                    edit_unit = e4.text_input("Unit", value=str(edit_product.get("unit", "unit")), key=f"edit_unit_{edit_id}")
                    e5, e6 = st.columns(2)
                    edit_sell = e5.number_input("Selling price (₹)", min_value=0.0, value=max(0.0, _safe_float(edit_product.get("sell_price"))), step=1.0, key=f"edit_sell_{edit_id}")
                    edit_buy = e6.number_input("Purchase price (₹) — Owner", min_value=0.0, value=max(0.0, _safe_float(edit_product.get("buy_price"))) if is_owner else 0.0, step=1.0, disabled=not is_owner, key=f"edit_buy_{edit_id}_{role}")
                    stock_value = st.number_input("Quantity", min_value=0, value=stock_default, step=1, key=f"edit_stock_value_{edit_id}_{stock_action}")
                    e9, e10 = st.columns(2)
                    edit_min = e9.number_input("Low-stock limit", min_value=0, value=max(0, _safe_int(edit_product.get("min_limit"), 5)), step=1, key=f"edit_min_{edit_id}")
                    edit_expiry = e10.text_input("Expiry (YYYY-MM-DD; blank if unknown)", value=str(edit_product.get("expiry", "")), key=f"edit_expiry_{edit_id}")
                    edit_submit = st.form_submit_button("Save Product Changes", type="primary")
                if edit_submit:
                    clean_edit_name = edit_name.strip()
                    if not clean_edit_name:
                        st.error("Product name is required.")
                    elif edit_expiry.strip() and _days_left(edit_expiry.strip()) is None:
                        st.error("Enter a valid expiry date in YYYY-MM-DD format, or leave it blank.")
                    elif not is_owner and edit_sell < 0:
                        st.error("Selling price cannot be negative.")
                    else:
                        with shop_lock(shop_id):
                            cur_data = _load_store()
                            cur_shop = _get_shop_record(cur_data, shop_id)
                            target = next((p for p in cur_shop.get("products", []) if str(p.get("id")) == edit_id), None) if cur_shop else None
                            duplicate = next((p for p in cur_shop.get("products", []) if str(p.get("id")) != edit_id and str(p.get("name", "")).strip().casefold() == clean_edit_name.casefold()), None) if cur_shop else None
                            if target is None:
                                st.error("Product no longer exists. Refresh and try again.")
                            elif duplicate:
                                st.error(f"Another product already uses this name ({duplicate.get('id')}). Choose a distinct name or edit that SKU.")
                            else:
                                old_stock = _safe_int(target.get("stock"))
                                target["name"] = clean_edit_name
                                target["brand"] = edit_brand.strip() or "General"
                                target["category"] = edit_category.strip() or "General"
                                target["unit"] = edit_unit.strip() or "unit"
                                target["sell_price"] = round(float(edit_sell), 2)
                                if is_owner:
                                    target["buy_price"] = round(float(edit_buy), 2)
                                    target["needs_cost_review"] = False
                                else:
                                    target["needs_cost_review"] = True
                                target["min_limit"] = int(edit_min)
                                target["expiry"] = edit_expiry.strip()
                                if stock_action == "Set Current Stock":
                                    target["stock"] = int(stock_value)
                                elif stock_action == "Add Restock Quantity":
                                    target["stock"] = old_stock + int(stock_value)
                                ok, msg = save_all_data(cur_data)
                                if ok:
                                    st.success(f"Updated {edit_id}. Stock: {old_stock} → {_safe_int(target.get('stock'))}.")
                                    _safe_rerun()
                                else:
                                    st.error(f"Product update failed: {msg}")

        if products:
            with st.container(border=True):
                st.subheader("🖼️ Attach / Replace Photo on Existing SKU")
                prod_map = {
                    f"{p.get('id')} — {p.get('name')} ({'Photo attached' if p.get('image_b64') else 'No photo'})": p.get("id")
                    for p in products
                }
                target_label = st.selectbox("Choose Existing Product", list(prod_map.keys()), key="after_photo_sku")
                target_id = prod_map[target_label]
                current_prod = next((p for p in products if p.get("id") == target_id), None)
                if current_prod:
                    cur_img = _product_photo_bytes(current_prod, allow_badge=False)
                    if cur_img:
                        st.image(cur_img, caption=f"Current photo for {current_prod.get('name')}", width=160)
                    else:
                        st.caption("No uploaded photo on this SKU yet.")
                after_upload = st.file_uploader(
                    "Upload Photo for Selected Product (JPG/PNG/JFIF)",
                    type=["jpg", "jpeg", "png", "jfif"],
                    key="after_photo_uploader",
                )
                c_save, c_clear = st.columns(2)
                if c_save.button("Save Photo to Product", type="primary", key="after_photo_save"):
                    photo_b64, photo_msg, photo_ok = _prepare_upload_photo(after_upload)
                    if after_upload is None:
                        st.warning("Choose a JPG, PNG, or JFIF file first.")
                    elif not photo_ok or not photo_b64:
                        st.error(photo_msg)
                    else:
                        with shop_lock(shop_id):
                            cur_data = _load_store()
                            cur_shop = _get_shop_record(cur_data, shop_id)
                            if cur_shop is not None:
                                rec = next((p for p in cur_shop["products"] if p.get("id") == target_id), None)
                                if rec is not None:
                                    rec["image_b64"] = photo_b64
                                    ok, msg = save_all_data(cur_data)
                                    if ok:
                                        st.session_state["stock_status_banner"] = (
                                            "success",
                                            f"Photo saved for {rec.get('id')} ({rec.get('name')}).",
                                        )
                                        _safe_rerun()
                                    else:
                                        st.error(f"Photo save failed: {msg}")
                if c_clear.button("Remove Photo", key="after_photo_clear"):
                    with shop_lock(shop_id):
                        cur_data = _load_store()
                        cur_shop = _get_shop_record(cur_data, shop_id)
                        if cur_shop is not None:
                            rec = next((p for p in cur_shop["products"] if p.get("id") == target_id), None)
                            if rec is not None:
                                rec.pop("image_b64", None)
                                ok, msg = save_all_data(cur_data)
                                if ok:
                                    st.session_state["stock_status_banner"] = (
                                        "info",
                                        f"Photo removed from {rec.get('id')} ({rec.get('name')}).",
                                    )
                                    _safe_rerun()
                                else:
                                    st.error(f"Remove failed: {msg}")

        st.subheader("📉 Low-Stock Reorder List")
        low_rows = [
            {
                "ID": p.get("id"),
                "Name": p.get("name"),
                "Stock": _safe_int(p.get("stock")),
                "Min": _safe_int(p.get("min_limit"), 5),
                "Flagged": bool(p.get("needs_cost_review")),
                "Photo": "Yes" if p.get("image_b64") else "No",
            }
            for p in products
            if _safe_int(p.get("stock")) <= _safe_int(p.get("min_limit"), 5)
        ]
        st.dataframe(low_rows, use_container_width=True, hide_index=True)

        if is_owner and products:
            with st.container(border=True):
                st.subheader("🗑️ Owner SKU Cleanup")
                del_map = {f"{p.get('id')} — {p.get('name')}": p.get("id") for p in products}
                del_choice = st.selectbox("Select SKU to delete", list(del_map.keys()), key="sku_delete_select")
                confirm_del = st.checkbox("Confirm permanent deletion", key="sku_delete_confirm")
                if st.button("Delete SKU", disabled=not confirm_del, key="sku_delete_btn"):
                    target_id = del_map[del_choice]
                    with shop_lock(shop_id):
                        cur_data = _load_store()
                        cur_shop = _get_shop_record(cur_data, shop_id)
                        if cur_shop is not None:
                            used_in_bills = any(
                                any(str(it.get("id")) == str(target_id) for it in bill.get("items", []))
                                for bill in cur_shop.get("bills", [])
                            )
                            used_in_holds = any(
                                any(str(it.get("id")) == str(target_id) for it in hold.get("items", []))
                                for hold in cur_shop.get("holds", [])
                            )
                            if used_in_bills or used_in_holds:
                                st.error("This product is linked to bill or hold history. It cannot be deleted; set its stock to zero instead.")
                            else:
                                cur_shop["products"] = [
                                    p for p in cur_shop["products"] if p.get("id") != target_id
                                ]
                                ok, msg = save_all_data(cur_data)
                                if ok:
                                    st.success(f"Deleted {target_id}.")
                                    _safe_rerun()
                                else:
                                    st.error(msg)

    with tab4:
        with st.container(border=True):
            st.subheader("📣 Promo Poster Studio")
            st.caption("Create a real PNG poster from the selected product photo. No external AI service is required.")
            mode = st.selectbox("Promo Mode", ["Brand Curiosity (No Price)", "Offer / Clearance"], key="promo_mode")
            selected_prod = None
            if products:
                pmap = {f"{p.get('id')} — {p.get('name')}": p for p in products}
                selected_prod = pmap[st.selectbox("Featured Item", list(pmap.keys()), key="promo_item")]
            promo_line = st.text_input(
                "Custom Line / Seasonal Hook",
                value="Fresh stock at your neighborhood counter.",
                key="promo_line",
            )
            offer_price = None
            if mode == "Offer / Clearance" and selected_prod is not None:
                base_sell = _safe_float(selected_prod.get("sell_price"))
                floor_price = _safe_float(selected_prod.get("buy_price")) + 1.0 if is_owner else 1.0
                offer_price = st.number_input(
                    "Offer Price", min_value=1.0, value=max(floor_price, base_sell), key="promo_offer_price"
                )
                if is_owner and offer_price < floor_price:
                    st.warning(f"Offer below profit floor ({format_currency(floor_price)}).")
            item_label = selected_prod.get("name") if selected_prod else "Daily Essentials"
            if offer_price is not None:
                price_text = f"SPECIAL PRICE  {format_currency(float(offer_price))}"
                copy_text = f"{shop_rec.get('shop_name')} — {item_label} now at {format_currency(float(offer_price))}! {promo_line}"
            else:
                price_text = ""
                copy_text = f"{shop_rec.get('shop_name')} — Discover {item_label}. {promo_line}"
            st.text_area("Copyable Promo Text", value=copy_text, height=90, key="promo_copy_text")

            poster_theme = st.selectbox(
                "Poster Style",
                ["Royal Blue", "Fresh Green", "Festive Orange"],
                key="promo_poster_theme",
                help="Choose a colour style for your shop advertisement.",
            )
            # If no real photo exists, use a clearly-labelled category illustration.
            real_photo = _product_photo_bytes(selected_prod, allow_badge=False) if selected_prod else None
            photo_bytes = real_photo or (
                _product_photo_bytes(selected_prod, allow_badge=True) if selected_prod else None
            )
            poster_bytes = build_promo_poster_bytes(
                shop_name=str(shop_rec.get("shop_name") or "Your Shop"),
                product_name=str(item_label),
                price_text=price_text,
                promo_line=str(promo_line),
                product_photo=photo_bytes,
                shop_contact=str(shop_rec.get("contact") or ""),
                theme=poster_theme,
                image_is_illustration=bool(selected_prod and real_photo is None),
            )
            st.image(poster_bytes, caption="Generated promotional poster", use_container_width=True)
            safe_shop_name = "".join(ch if ch.isalnum() else "_" for ch in str(shop_rec.get("shop_name") or "shop"))
            st.download_button(
                "⬇️ Download Poster (PNG)", data=poster_bytes,
                file_name=f"{safe_shop_name}_promo.png", mime="image/png", key="promo_download_png"
            )
            if st.button("Save Promo Note", key="promo_save_btn"):
                with shop_lock(shop_id):
                    cur_data = _load_store()
                    cur_shop = _get_shop_record(cur_data, shop_id)
                    if cur_shop is not None:
                        cur_shop["promos"].append({
                            "timestamp": datetime.now().isoformat(timespec="seconds"),
                            "mode": mode,
                            "text": copy_text,
                        })
                        ok, msg = save_all_data(cur_data)
                        if ok:
                            st.success(f"Promo saved ({len(cur_shop['promos'])} total).")
                        else:
                            st.error(msg)
            if promos:
                st.caption(f"Saved promos in workspace: {len(promos)}")


    with tab5:
        st.subheader("📊 Reports & Business Records")
        st.caption("View your shop's sales here. You do not need to download a file to understand your business performance.")
        report_period = st.selectbox("Report period", ["All Time", "Today", "Last 7 Days", "This Month", "Custom Dates"], key="reports_period")
        report_start = None
        report_end = date.today()
        if report_period == "Today":
            report_start = date.today()
        elif report_period == "Last 7 Days":
            report_start = date.today() - timedelta(days=6)
        elif report_period == "This Month":
            report_start = date.today().replace(day=1)
        elif report_period == "Custom Dates":
            d1, d2 = st.columns(2)
            report_start = d1.date_input("From date", value=date.today() - timedelta(days=30), key="reports_from")
            report_end = d2.date_input("To date", value=date.today(), key="reports_to")
            if report_start > report_end:
                st.error("The start date must be on or before the end date.")
                report_start = report_end
        completed_bills = [b for b in bills if str(b.get("status", "PAID")).upper() not in {"VOID", "CANCELLED"}]
        if report_start is not None:
            completed_bills = [b for b in completed_bills if report_start.isoformat() <= str(b.get("timestamp", ""))[:10] <= report_end.isoformat()]
        total_sales = sum(max(0.0, _safe_float(b.get("total")) - _safe_float(b.get("refund_total"))) for b in completed_bills)
        total_bills = len(completed_bills)
        average_bill = total_sales / total_bills if total_bills else 0.0
        rc1, rc2, rc3 = st.columns(3)
        rc1.metric("Recorded Sales", format_currency(total_sales))
        rc2.metric("Completed Bills", str(total_bills))
        rc3.metric("Average Bill", format_currency(average_bill))

        report_rows = []
        for b in sorted(completed_bills, key=lambda x: str(x.get("timestamp", "")), reverse=True):
            row = {
                "Bill Number": b.get("bill_id", ""),
                "Date & Time": b.get("timestamp", ""),
                "Customer": b.get("customer") or "Walk-in Customer",
                "Payment": b.get("payment_mode", "Cash"),
                "Bill Amount": format_currency(max(0.0, _safe_float(b.get("total")) - _safe_float(b.get("refund_total")))),
                "Status": b.get("status", "PAID"),
            }
            if is_owner:
                row["Profit (known costs)"] = format_currency(_safe_float(b.get("profit")) - _safe_float(b.get("profit_refund")))
                row["Cost Review"] = "Pending" if _bill_cost_review_pending(b) else "Complete"
            report_rows.append(row)
        if report_rows:
            st.markdown("**Recent completed sales**")
            st.dataframe(report_rows, use_container_width=True, hide_index=True)
        else:
            st.info("No completed sales yet. Once a bill is completed, it will appear here automatically.")

        st.markdown("**Print this report**")
        st.components.v1.html(
            _sales_report_print_html(
                completed_bills, is_owner=is_owner,
                shop_name=str(shop_rec.get("shop_name", shop_id)),
                period=(f"{report_start.isoformat()} to {report_end.isoformat()}" if report_start is not None else "All Time"),
            ),
            height=78, scrolling=False,
        )

        with st.expander("⬇️ Download a spreadsheet-compatible report"):
            st.write("Download a simple report that opens in Microsoft Excel or Google Sheets.")
            csv_data = _bills_csv(completed_bills, is_owner=is_owner)
            st.download_button(
                "Download Sales Report (opens in Excel / Google Sheets)",
                data=csv_data.encode("utf-8-sig"),
                file_name=f"{shop_id}_sales_report.csv",
                mime="text/csv",
                key="reports_download_sales",
                help="After downloading, open the file with Excel or import it into Google Sheets.",
            )
            st.download_button(
                "📗 Download Excel Workbook (.xlsx)",
                data=_sales_xlsx(completed_bills, is_owner=is_owner, shop_name=str(shop_rec.get("shop_name", shop_id))),
                file_name=f"{shop_id}_sales_report.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="reports_download_xlsx",
                help="Includes a sales summary and a separate sold-items sheet.",
            )
            st.download_button(
                "📄 Download Sales Report (PDF)",
                data=_sales_report_pdf(completed_bills, is_owner=is_owner, shop_name=str(shop_rec.get("shop_name", shop_id))),
                file_name=f"{shop_id}_sales_report.pdf",
                mime="application/pdf",
                key="reports_download_pdf",
                help="A print-friendly PDF summary of sales and bill records.",
            )
            st.caption("The report includes completed bills only, net of recorded refunds. Owner-only profit details are hidden from workers.")

if __name__ == "__main__":
    main()
