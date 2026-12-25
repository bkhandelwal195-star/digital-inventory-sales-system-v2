import hashlib
import json
from datetime import datetime, date
from typing import Any, Dict, List, Optional

import streamlit as st

from languages import LANGUAGE_LABELS, SUPPORTED_LANGUAGES, get_text
from storage_engine import load_all_data, normalize_shop_id, save_all_data, shop_lock

st.set_page_config(page_title="SmartShop Manager v2", page_icon="🏪", layout="wide")


def _hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _seed_demo_shop(data: Dict[str, Any]) -> Dict[str, Any]:
    shops = data.setdefault("shops", {})
    if "demo_shop" not in shops:
        shops["demo_shop"] = {
            "name": "Chandralekha General Store",
            "owner": "Demo Owner",
            "contact": "demo@smartshop.local",
            "owner_password_hash": _hash_secret("owner123"),
            "user_password_hash": _hash_secret("demo123"),
            "items": [
                {"sku": "SKU-101", "name": "Toor Dal 1kg", "price": 145.0, "cost": 120.0, "qty": 18, "expiry": "2027-06-30"},
                {"sku": "SKU-102", "name": "Bath Soap Pack", "price": 90.0, "cost": 70.0, "qty": 4, "expiry": "2027-02-15"},
            ],
            "sales": [],
        }
    return data


def _verify_role_password(shop: Dict[str, Any], role: str, password: str) -> bool:
    digest = _hash_secret(password)
    if role == "owner":
        stored = shop.get("owner_password_hash") or shop.get("password_hash")
        return bool(stored and digest == stored)
    stored_user = shop.get("user_password_hash")
    if stored_user:
        return digest == stored_user
    return password == "demo123"


def _days_until_expiry(expiry_str: str) -> Optional[int]:
    try:
        exp = date.fromisoformat(str(expiry_str).strip())
        return (exp - date.today()).days
    except ValueError:
        return None


def _render_landing_cards() -> None:
    c1, c2, c3, c4 = st.columns(4)
    c1.info("**1. Visual Catalog**\n\nSKU, brand, price & stock lookup.")
    c2.info("**2. Multi-Item POS**\n\nCart billing & live stock deduction.")
    c3.info("**3. Expiry Guard**\n\nOwner alerts for ≤30d & expired.")
    c4.info("**4. Profit & Backup**\n\nOwner margins & JSON restore.")


def _sanitize_sale_for_user(sale: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "time": sale.get("time", ""),
        "sku": sale.get("sku", ""),
        "name": sale.get("name", ""),
        "qty": int(sale.get("qty", 0)),
        "total": float(sale.get("total", 0.0)),
    }


def main() -> None:
    st.session_state.setdefault("lang", "en")
    st.session_state.setdefault("active_shop_id", "")
    st.session_state.setdefault("active_role", "")

    data = _seed_demo_shop(load_all_data())
    shops: Dict[str, Any] = data.get("shops", {})

    active_id = st.session_state.get("active_shop_id", "")
    active_role = st.session_state.get("active_role", "")
    is_owner = bool(active_id and active_id in shops and active_role == "owner")

    with st.sidebar:
        st.subheader("Session")
        if active_id and active_id in shops:
            st.caption(f"Role: **{active_role.upper()}**")
            if is_owner:
                st.subheader("💾 Owner Data Safety")
                payload = json.dumps(shops[active_id], indent=2, ensure_ascii=False)
                st.download_button("⬇️ Backup Shop JSON", payload, f"{active_id}_backup.json", "application/json")
                uploaded = st.file_uploader("Restore Backup (.json)", type=["json"])
                if uploaded is not None:
                    try:
                        restored = json.loads(uploaded.getvalue().decode("utf-8"))
                        if isinstance(restored, dict) and isinstance(restored.get("items", []), list):
                            with shop_lock(active_id):
                                fresh = _seed_demo_shop(load_all_data())
                                existing = fresh["shops"].get(active_id, {})
                                restored["owner_password_hash"] = existing.get("owner_password_hash", _hash_secret("owner123"))
                                restored["user_password_hash"] = existing.get("user_password_hash", _hash_secret("demo123"))
                                fresh["shops"][active_id] = restored
                                ok, msg = save_all_data(fresh)
                            if ok:
                                st.success("Backup restored.")
                                st.rerun()
                            st.error(msg)
                        else:
                            st.error("Backup JSON must be an object with an items list.")
                    except Exception as exc:
                        st.error(f"Invalid JSON: {exc}")
            if st.button("Logout"):
                st.session_state["active_shop_id"] = ""
                st.session_state["active_role"] = ""
                st.rerun()
        else:
            st.caption("Sign in to access your workspace.")

    lang = st.selectbox(
        "Language / ಭಾಷೆ / भाषा",
        options=list(SUPPORTED_LANGUAGES),
        index=list(SUPPORTED_LANGUAGES).index(st.session_state["lang"]) if st.session_state["lang"] in SUPPORTED_LANGUAGES else 0,
        format_func=lambda code: LANGUAGE_LABELS.get(code, code),
    )
    st.session_state["lang"] = lang

    st.title(f"🏪 {get_text(lang, 'app_title')}")
    st.caption(get_text(lang, "app_subtitle"))

    if not active_id or active_id not in shops or active_role not in ("owner", "user"):
        st.write("Enter your shop workspace — role-separated Owner and User views, live stock, and JSON backups.")
        _render_landing_cards()

        if st.button(f"🚀 {get_text(lang, 'demo_cta')} (User View)", type="primary", use_container_width=True):
            with shop_lock("demo_shop"):
                fresh = _seed_demo_shop(load_all_data())
                save_all_data(fresh)
            st.session_state["active_shop_id"] = "demo_shop"
            st.session_state["active_role"] = "user"
            st.rerun()

        col_login, col_reg = st.columns(2)
        with col_login:
            st.subheader(f"🔐 {get_text(lang, 'owner_login')} / Staff")
            uid = normalize_shop_id(st.text_input(get_text(lang, "user_id"), value="demo_shop"))
            role_choice = st.selectbox("Sign in as", options=["owner", "user"], format_func=lambda r: "Shop Owner (Full + Profit)" if r == "owner" else "User / Billing (POS Only)")
            pwd = st.text_input(get_text(lang, "password"), type="password")
            if st.button(get_text(lang, "open_shop"), use_container_width=True):
                shop = shops.get(uid)
                if shop and _verify_role_password(shop, role_choice, pwd):
                    st.session_state["active_shop_id"] = uid
                    st.session_state["active_role"] = role_choice
                    st.rerun()
                st.error("Invalid shop ID, role, or password.")

        with col_reg:
            st.subheader("📝 Create Private Shop Account")
            with st.form("register_shop_form"):
                shop_name = st.text_input("Shop Name", placeholder="Vijayanagara Kirani Store")
                contact = st.text_input("Phone or Gmail", placeholder="9876543210")
                new_uid_raw = st.text_input("Choose Unique User ID", placeholder="vijay_store")
                owner_pwd = st.text_input("Owner Password (4+ chars)", type="password")
                staff_pwd = st.text_input("User/Staff Password (optional)", type="password")
                if st.form_submit_button("Register Private Workspace", use_container_width=True):
                    new_uid = normalize_shop_id(new_uid_raw)
                    if not shop_name.strip() or not new_uid or len(owner_pwd) < 4:
                        st.warning("Enter shop name, valid user ID, and owner password (4+ chars).")
                    elif new_uid in shops:
                        st.error("That User ID is already taken.")
                    else:
                        staff_hash = _hash_secret(staff_pwd) if staff_pwd else _hash_secret(owner_pwd)
                        with shop_lock(new_uid):
                            fresh = _seed_demo_shop(load_all_data())
                            fresh["shops"][new_uid] = {
                                "name": shop_name.strip(),
                                "owner": shop_name.strip(),
                                "contact": contact.strip(),
                                "owner_password_hash": _hash_secret(owner_pwd),
                                "user_password_hash": staff_hash,
                                "items": [],
                                "sales": [],
                            }
                            ok, msg = save_all_data(fresh)
                        if ok:
                            st.session_state["active_shop_id"] = new_uid
                            st.session_state["active_role"] = "owner"
                            st.success("Private owner workspace created.")
                            st.rerun()
                        st.error(msg)
        return

    shop = shops[active_id]
    items: List[Dict[str, Any]] = shop.setdefault("items", [])
    sales: List[Dict[str, Any]] = shop.setdefault("sales", [])

    st.subheader(f"🏪 {shop.get('name', active_id)}")

    if is_owner:
        low_stock = [it for it in items if int(it.get("qty", 0)) <= 5]
        if low_stock:
            st.warning("Low stock (≤ 5 units): " + ", ".join(f"{it['name']} ({it['qty']})" for it in low_stock))
        tab_names = [
            get_text(lang, "pos_billing"),
            get_text(lang, "stockroom"),
            get_text(lang, "expiry_guard"),
            get_text(lang, "profit_analytics"),
        ]
        tabs = st.tabs(tab_names)
        tab_pos, tab_stock, tab_expiry, tab_analytics = tabs
    else:
        tab_pos, tab_bills = st.tabs([get_text(lang, "pos_billing"), "Recent Bills"])
        tab_stock = tab_expiry = tab_analytics = None

    with tab_pos:
        if not items:
            st.info("No items available for billing yet.")
        else:
            skus = [str(it.get("sku", "")) for it in items]
            labels = [f"{it.get('sku')} - {it.get('name')} (₹{float(it.get('price', 0.0)):.2f}, qty {int(it.get('qty', 0))})" for it in items]
            selected_sku = st.selectbox("Select Item", options=skus, format_func=lambda s: labels[skus.index(s)])
            current = next((it for it in items if str(it.get("sku", "")) == selected_sku), items[0])
            avail = int(current.get("qty", 0))
            qty = st.number_input("Quantity", min_value=1, max_value=max(1, avail), value=1)
            if st.button("Record Sale", type="primary", disabled=avail < 1):
                with shop_lock(active_id):
                    fresh = _seed_demo_shop(load_all_data())
                    target = next((it for it in fresh["shops"][active_id]["items"] if str(it.get("sku", "")) == selected_sku), None)
                    if target is None or int(target.get("qty", 0)) < int(qty):
                        st.error("Insufficient stock or item changed.")
                    else:
                        target["qty"] = int(target["qty"]) - int(qty)
                        total = float(target.get("price", 0.0)) * int(qty)
                        profit = (float(target.get("price", 0.0)) - float(target.get("cost", 0.0))) * int(qty)
                        fresh["shops"][active_id]["sales"].append(
                            {
                                "time": datetime.now().isoformat(timespec="seconds"),
                                "sku": target.get("sku", ""),
                                "name": target.get("name", ""),
                                "qty": int(qty),
                                "total": total,
                                "profit": profit,
                            }
                        )
                        ok, msg = save_all_data(fresh)
                        if ok:
                            st.success(f"Bill recorded: ₹{total:.2f}")
                            st.rerun()
                        st.error(msg)

    if not is_owner:
        with tab_bills:
            revenue = sum(float(s.get("total", 0.0)) for s in sales)
            m1, m2 = st.columns(2)
            m1.metric("Bills", len(sales))
            m2.metric("Total Billed", f"₹{revenue:.2f}")
            st.dataframe([_sanitize_sale_for_user(s) for s in sales], use_container_width=True)
        return

    with tab_stock:
        with st.form("add_item_form", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            sku = c1.text_input("SKU", placeholder="SKU-103")
            name = c2.text_input("Item Name", placeholder="Sugar 1kg")
            expiry = c3.text_input("Expiry (YYYY-MM-DD)", value="2027-12-31")
            c4, c5, c6 = st.columns(3)
            price = c4.number_input("Sell Price (₹)", min_value=0.0, value=50.0, step=1.0)
            cost = c5.number_input("Cost Price (₹)", min_value=0.0, value=40.0, step=1.0)
            qty = c6.number_input("Opening Qty", min_value=0, value=10, step=1)
            if st.form_submit_button("Add Item"):
                if sku.strip() and name.strip():
                    with shop_lock(active_id):
                        fresh = _seed_demo_shop(load_all_data())
                        fresh["shops"][active_id]["items"].append(
                            {
                                "sku": sku.strip(),
                                "name": name.strip(),
                                "price": float(price),
                                "cost": float(cost),
                                "qty": int(qty),
                                "expiry": expiry.strip(),
                            }
                        )
                        ok, msg = save_all_data(fresh)
                        if ok:
                            st.success("Item added.")
                            st.rerun()
                        st.error(msg)
        st.dataframe(items, use_container_width=True)

    with tab_expiry:
        if not items:
            st.info("No items to track.")
        else:
            rows = []
            for it in items:
                exp_raw = str(it.get("expiry", "N/A"))
                days = _days_until_expiry(exp_raw)
                status = "Check date" if days is None else ("Expired" if days < 0 else ("≤ 30 days" if days <= 30 else "OK"))
                rows.append({"sku": it.get("sku"), "name": it.get("name"), "qty": it.get("qty"), "expiry": exp_raw, "days_left": days, "status": status})
            st.dataframe(rows, use_container_width=True)

    with tab_analytics:
        revenue = sum(float(s.get("total", 0.0)) for s in sales)
        profit = sum(float(s.get("profit", 0.0)) for s in sales)
        m1, m2, m3 = st.columns(3)
        m1.metric("Bills", len(sales))
        m2.metric("Revenue", f"₹{revenue:.2f}")
        m3.metric("Profit", f"₹{profit:.2f}")
        st.dataframe(sales, use_container_width=True)


if __name__ == "__main__":
    main()
