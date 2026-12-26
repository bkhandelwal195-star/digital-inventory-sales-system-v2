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
            return base64.b64decode(img_b64.encode("ascii"))
        except Exception:
            pass
    asset_ref = prod.get("demo_asset")
    if asset_ref:
        path = resolve_demo_asset_path(str(asset_ref))
        raw = load_image_bytes_safe(path)
        if raw:
            return raw
    if not allow_badge:
        return None
    return build_category_badge_bytes(
        str(prod.get("name", "SKU")),
        str(prod.get("category", "General")),
        size=180,
    )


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
            "3. **Stockroom:** Add/restock SKUs, flag cost reviews for Owner, and monitor low-stock reorder lists.\n"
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
    with st.container(border=True):
        st.subheader("💾 Data Safety")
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

    st.title(f"🏪 {get_text(lang, 'title')}")
    st.caption(get_text(lang, "subtitle"))
    lang_choice = st.selectbox(
        "Language / ಭಾಷೆ / भाषा",
        options=list(SUPPORTED_LANGUAGES),
        index=list(SUPPORTED_LANGUAGES).index(lang) if lang in SUPPORTED_LANGUAGES else 0,
        format_func=lambda code: LANGUAGE_LABELS.get(code, code),
        key="login_lang_select",
    )
    if lang_choice != lang:
        st.session_state["lang"] = lang_choice
        _safe_rerun()

    st.write(
        "Enter your shop workspace — isolated multi-shop accounts, visual catalog, "
        "POS billing, and safe promos."
    )
    f1, f2, f3, f4 = st.columns(4)
    f1.markdown("**1. Visual Catalog**\n\nClean text + Brand + Price lookup.")
    f2.markdown("**2. Multi-Item POS**\n\nCart, Cash/UPI split, expiry guard.")
    f3.markdown("**3. Expiry Guard**\n\nFlags <=30 days & expired stock.")
    f4.markdown("**4. Promo Studio**\n\nProfit-safe ads & copyable text.")

    st.info(
        "DEMO mode uses sample records. Streamlit Cloud storage is ephemeral — "
        "download JSON backups before closing."
    )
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

    st.caption("Demo Owner: demo_shop / owner123 · Demo Worker: demo_shop / worker_1 / demo123")
    st.subheader(f"🔐 {get_text(lang, 'owner_login')}")
    with st.form("login_form"):
        shop_id_in = st.text_input(get_text(lang, "user_id"), value="demo_shop")
        role_choice = st.selectbox("Sign in as", ["Shop Owner", "Scoped Worker"])
        worker_id_in = st.text_input("Worker ID (for Worker sign-in)", value="worker_1")
        secret_in = st.text_input(get_text(lang, "password"), type="password")
        submitted = st.form_submit_button("Open My Private Shop", type="primary")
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

    st.subheader("📝 Create Private Shop Account")
    with st.form("register_form"):
        shop_name = st.text_input("Shop Name", value="Vijayanagara Kirani Store")
        contact = st.text_input("Phone or Gmail", value="9876543210")
        new_shop_id = normalize_shop_id(st.text_input("Choose Unique User ID", value="vijay_store"))
        owner_pw = st.text_input("Owner Password (4+ chars)", type="password")
        worker_pw = st.text_input("Worker PIN / Password (optional)", type="password")
        reg_submit = st.form_submit_button("Register Private Workspace")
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

    _render_quick_help()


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
                            st.success("Demo state reset.")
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

    tab1, tab2, tab3, tab4 = st.tabs([
        get_text(lang, "tab_counter"),
        get_text(lang, "tab_billing"),
        get_text(lang, "tab_shelves"),
        get_text(lang, "tab_promo"),
    ])

    # Tab 1: Owner / Worker Counter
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
            rows =
