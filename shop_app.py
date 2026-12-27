import base64
import csv
import io
import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from auth_roles import (
    authenticate_shop_session,
    ensure_demo_shop,
    hash_secret,
    normalize_shop_id,
    reset_demo_shop_data,
)
from languages import LANGUAGE_LABELS, SUPPORTED_LANGUAGES, get_text
from storage_engine import (
    load_all_data,
    resolve_demo_asset_path,
    save_all_data,
    shop_lock,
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
        return num if num == num else default
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _days_left(expiry_str: str) -> Optional[int]:
    if not expiry_str:
        return None
    try:
        exp = date.fromisoformat(str(expiry_str).strip()[:10])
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
    if not isinstance(shop_obj.get("products"), list) or not isinstance(shop_obj.get("bills"), list):
        return False, "Backup missing valid 'products' or 'bills' lists.", None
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
        cols.append("profit")
    writer = csv.DictWriter(buf, fieldnames=cols)
    writer.writeheader()
    for b in bills:
        row = {
            "bill_id": b.get("bill_id", ""),
            "timestamp": b.get("timestamp", ""),
            "customer": b.get("customer", ""),
            "phone": b.get("phone", ""),
            "payment_mode": b.get("payment_mode", "Cash"),
            "total": _safe_float(b.get("total")),
            "status": b.get("status", "PAID"),
        }
        if is_owner:
            row["profit"] = _safe_float(b.get("profit"))
        writer.writerow(row)
    return buf.getvalue()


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
            "2. **POS:** Add multiple items to cart, enter Cash Paid (UPI/change auto-calculates), save HOLD, Cancel invalid holds, or refund bills.\n"
            "3. **Stockroom:** Add/restock SKUs, type custom categories, attach photos afterward, and see live add/update status.\n"
            "4. **Backup:** Download JSON before Streamlit Cloud sleeps so your shop data is safe."
        )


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
    data = ensure_demo_shop(load_all_data())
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
            fresh_data = ensure_demo_shop(load_all_data())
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
                            cur_data = ensure_demo_shop(load_all_data())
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
                        cur_data = ensure_demo_shop(load_all_data())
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
            data = ensure_demo_shop(load_all_data())
            shop_rec = _get_shop_record(data, shop_id)

            if shop_id == "demo_shop":
                _render_demo_badge()
                if st.button("Reset Demo State", use_container_width=True, key="sidebar_reset_demo"):
                    with shop_lock("demo_shop"):
                        fresh = reset_demo_shop_data(load_all_data())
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
                            cur_data = ensure_demo_shop(load_all_data())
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
                            cur_data = ensure_demo_shop(load_all_data())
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

    data = ensure_demo_shop(load_all_data())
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
            if b.get("status") == "VOID":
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

        total_rev = sum(_safe_float(b.get("total")) for b in filtered_bills)
        total_prof = sum(_safe_float(b.get("profit")) for b in filtered_bills)
        cash_sum, upi_sum, split_sum = payment_split_summary(filtered_bills)

        out_of_stock = [p for p in products if _safe_int(p.get("stock")) <= 0]
        low_items = [
            p for p in products if _safe_int(p.get("stock")) <= _safe_int(p.get("min_limit"), 5)
        ]
        expiring_soon = []
        expired_items = []
        saved_value = 0.0
        for p in products:
            dl = _days_left(str(p.get("expiry", "")))
            if dl is None:
                continue
            val = _safe_float(p.get("sell_price")) * _safe_int(p.get("stock"))
            if dl < 0:
                expired_items.append((p, dl))
            elif dl <= 30:
                expiring_soon.append((p, dl))
            saved_value += val

        c1, c2, c3, c4 = st.columns(4)
        c1.metric(get_text(lang, "rev"), format_currency(total_rev))
        c1.caption(
            f"Cash: {format_currency(cash_sum)} | UPI: {format_currency(upi_sum)} | "
            f"Split: {format_currency(split_sum)}"
        )
        if is_owner:
            c2.metric(get_text(lang, "prof"), format_currency(total_prof))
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
            if not query
            or query in str(p.get("id", "")).lower()
            or query in str(p.get("brand", "")).lower()
            or query in str(p.get("name", "")).lower()
            or query in str(p.get("category", "")).lower()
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
                    for item in cart:
                        line = item["qty"] * item["sell_price"]
                        subtotal += line
                        st.write(f"• {item['name']} × {item['qty']} = **{format_currency(line)}**")
                    st.markdown(f"### Total: {format_currency(subtotal)}")
                    cust_name = st.text_input("Customer Name", value="Walk-in", key="pos_cust_name")
                    cust_phone = st.text_input("Phone / WhatsApp (optional)", key="pos_cust_phone")
                    pay_mode = st.selectbox("Payment Mode", ["Cash", "UPI", "Split"], key="pos_pay_mode")
                    cash_given = st.number_input(
                        "Cash Received",
                        min_value=0.0,
                        value=float(subtotal),
                        step=10.0,
                        key="pos_cash_given",
                    )
                    if pay_mode == "Cash" and cash_given < subtotal:
                        st.warning("Cash received is less than bill total.")
                    elif pay_mode == "Cash":
                        st.caption(f"Change to return: {format_currency(cash_given - subtotal)}")
                    elif pay_mode == "Split":
                        upi_part = max(0.0, subtotal - cash_given)
                        st.caption(
                            f"Cash: {format_currency(min(cash_given, subtotal))} | "
                            f"UPI balance: {format_currency(upi_part)}"
                        )

                    b_col1, b_col2, b_col3 = st.columns(3)
                    if b_col1.button("Complete Bill", type="primary", use_container_width=True, key="pos_complete"):
                        with shop_lock(shop_id):
                            cur_data = ensure_demo_shop(load_all_data())
                            cur_shop = _get_shop_record(cur_data, shop_id)
                            if cur_shop is None:
                                st.error("Shop missing.")
                            else:
                                prod_by_id = {p.get("id"): p for p in cur_shop["products"]}
                                stock_ok = True
                                for c_item in cart:
                                    p_rec = prod_by_id.get(c_item["id"])
                                    if not p_rec or _safe_int(p_rec.get("stock")) < c_item["qty"]:
                                        st.error(f"Insufficient stock for {c_item['name']}.")
                                        stock_ok = False
                                        break
                                if stock_ok:
                                    bill_profit = 0.0
                                    for c_item in cart:
                                        p_rec = prod_by_id[c_item["id"]]
                                        p_rec["stock"] = _safe_int(p_rec.get("stock")) - c_item["qty"]
                                        p_rec["sold_qty"] = _safe_int(p_rec.get("sold_qty")) + c_item["qty"]
                                        bill_profit += (
                                            c_item["sell_price"] - _safe_float(p_rec.get("buy_price"))
                                        ) * c_item["qty"]
                                    bill_id = f"B{len(cur_shop['bills']) + 1001}"
                                    bill_obj = {
                                        "bill_id": bill_id,
                                        "timestamp": datetime.now().isoformat(timespec="seconds"),
                                        "customer": cust_name.strip() or "Walk-in",
                                        "phone": cust_phone.strip(),
                                        "payment_mode": pay_mode,
                                        "items": list(cart),
                                        "total": round(subtotal, 2),
                                        "profit": round(bill_profit, 2),
                                        "status": "PAID",
                                        "returned_qty": {},
                                    }
                                    cur_shop["bills"].append(bill_obj)
                                    ok, msg = save_all_data(cur_data)
                                    if ok:
                                        st.session_state["last_bill"] = bill_obj
                                        st.session_state["cart"] = []
                                        st.success(f"Bill {bill_id} saved.")
                                        _safe_rerun()
                                    else:
                                        st.error(msg)

                    if b_col2.button("Save HOLD", use_container_width=True, key="pos_hold"):
                        with shop_lock(shop_id):
                            cur_data = ensure_demo_shop(load_all_data())
                            cur_shop = _get_shop_record(cur_data, shop_id)
                            if cur_shop is not None:
                                hold_id = f"H{len(cur_shop['holds']) + 101}"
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
                "⬇️ Download Receipt (.txt)",
                data="\n".join(lines).encode("utf-8"),
                file_name=f"{last_bill.get('bill_id', 'receipt')}.txt",
                mime="text/plain",
                key="pos_download_receipt",
            )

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
                            cur_data = ensure_demo_shop(load_all_data())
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
                if b.get("status") != "VOID" and st.button(f"↩️ Return / Refund {bid}", key=f"ret_{bid}"):
                    with shop_lock(shop_id):
                        cur_data = ensure_demo_shop(load_all_data())
                        cur_shop = _get_shop_record(cur_data, shop_id)
                        if cur_shop is not None:
                            target_b = next(
                                (x for x in cur_shop["bills"] if x.get("bill_id") == bid), None
                            )
                            if target_b and target_b.get("status") != "VOID":
                                prod_map = {p.get("id"): p for p in cur_shop["products"]}
                                for it in target_b.get("items", []):
                                    p_rec = prod_map.get(it.get("id"))
                                    if p_rec:
                                        p_rec["stock"] = _safe_int(p_rec.get("stock")) + _safe_int(it.get("qty"))
                                target_b["status"] = "VOID"
                                cur_shop["returns"].append({
                                    "return_id": f"R{len(cur_shop['returns']) + 1}",
                                    "bill_id": bid,
                                    "timestamp": datetime.now().isoformat(timespec="seconds"),
                                    "refund_amount": _safe_float(target_b.get("total")),
                                })
                                ok, msg = save_all_data(cur_data)
                                if ok:
                                    st.success(f"Bill {bid} refunded & stock restored.")
                                    _safe_rerun()
                                else:
                                    st.error(msg)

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
                expiry = fc6.text_input("Expiry (YYYY-MM-DD)", value="2027-06-30")
                buy_price_in = (
                    fc7.number_input("Buy Price (Owner)", min_value=0.0, value=35.0, step=1.0)
                    if is_owner
                    else 0.0
                )
                needs_review = False if is_owner else st.checkbox("Flag needs_cost_review for Owner")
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
                    else:
                        photo_b64, photo_msg, photo_ok = _prepare_upload_photo(uploaded_photo)
                        if not photo_ok:
                            err_txt = f"Product NOT saved: {photo_msg}"
                            st.session_state["stock_status_banner"] = ("error", err_txt)
                            st.error(err_txt)
                        else:
                            with shop_lock(shop_id):
                                cur_data = ensure_demo_shop(load_all_data())
                                cur_shop = _get_shop_record(cur_data, shop_id)
                                if cur_shop is None:
                                    st.error("Shop record missing.")
                                else:
                                    existing = next(
                                        (
                                            p
                                            for p in cur_shop["products"]
                                            if str(p.get("name", "")).strip().lower() == clean_name.lower()
                                        ),
                                        None,
                                    )
                                    if existing is None:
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
                                    else:
                                        existing["stock"] = _safe_int(existing.get("stock")) + int(stock_add)
                                        existing["sell_price"] = round(sell_price, 2)
                                        existing["category"] = final_category
                                        existing["min_limit"] = int(min_limit)
                                        if expiry.strip():
                                            existing["expiry"] = expiry.strip()
                                        if is_owner:
                                            existing["buy_price"] = round(buy_price_in, 2)
                                            existing["needs_cost_review"] = False
                                        elif needs_review:
                                            existing["needs_cost_review"] = True
                                        if photo_b64:
                                            existing["image_b64"] = photo_b64
                                        status_msg = (
                                            f"UPDATED {existing.get('id')} ({existing.get('name')}) · "
                                            f"Category: {final_category} · Stock: {existing['stock']} · "
                                            f"Photo: {'Updated' if photo_b64 else 'Kept'}"
                                        )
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
                            cur_data = ensure_demo_shop(load_all_data())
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
                        cur_data = ensure_demo_shop(load_all_data())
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
                        cur_data = ensure_demo_shop(load_all_data())
                        cur_shop = _get_shop_record(cur_data, shop_id)
                        if cur_shop is not None:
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
                    cur_data = ensure_demo_shop(load_all_data())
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
        completed_bills = [b for b in bills if str(b.get("status", "PAID")).upper() not in {"VOID", "CANCELLED"}]
        total_sales = sum(_safe_float(b.get("total")) for b in completed_bills)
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
                "Bill Amount": format_currency(_safe_float(b.get("total"))),
                "Status": b.get("status", "PAID"),
            }
            if is_owner:
                row["Profit"] = format_currency(_safe_float(b.get("profit")))
            report_rows.append(row)
        if report_rows:
            st.markdown("**Recent completed sales**")
            st.dataframe(report_rows, use_container_width=True, hide_index=True)
        else:
            st.info("No completed sales yet. Once a bill is completed, it will appear here automatically.")

        with st.expander("⬇️ Download or share a spreadsheet report"):
            st.write("This creates a report file that opens in Microsoft Excel or Google Sheets. You do not need to know anything about CSV files.")
            csv_data = _bills_csv(completed_bills, is_owner=is_owner)
            st.download_button(
                "Download Sales Report (Excel / Google Sheets)",
                data=csv_data.encode("utf-8-sig"),
                file_name=f"{shop_id}_sales_report.csv",
                mime="text/csv",
                key="reports_download_sales",
                help="After downloading, open the file with Excel or import it into Google Sheets.",
            )
            st.caption("The downloaded report contains completed bills only. Owner-only profit details are hidden from workers.")

if __name__ == "__main__":
    main()
