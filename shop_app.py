import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import streamlit as st

from auth_roles import default_items, ensure_demo_shop, hash_secret, verify_role_password
from languages import LANGUAGE_LABELS, SUPPORTED_LANGUAGES, get_text
from storage_engine import load_all_data, normalize_shop_id, save_all_data, shop_lock
from ui_theme import CATEGORY_ICONS, render_banner, render_feature_cards, render_sku_tile

st.set_page_config(
    page_title="SmartShop Manager v2",
    page_icon="🏪",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _days_until_expiry(expiry_str: str) -> Optional[int]:
    try:
        exp = date.fromisoformat(str(expiry_str).strip())
        return (exp - date.today()).days
    except ValueError:
        return None


def main() -> None:
    st.session_state.setdefault("lang", "en")
    st.session_state.setdefault("active_shop_id", "")
    st.session_state.setdefault("active_role", "")
    st.session_state.setdefault("cart", [])

    with shop_lock("demo_shop"):
        data = ensure_demo_shop(load_all_data())
        save_all_data(data)

    shops: Dict[str, Any] = data.get("shops", {})
    active_id = st.session_state.get("active_shop_id", "")
    active_role = st.session_state.get("active_role", "")
    is_logged_in = bool(active_id and active_id in shops and active_role in ("owner", "user"))
    is_owner = bool(is_logged_in and active_role == "owner")

    with st.sidebar:
        st.markdown("### 🏪 SmartShop v2")
        lang = st.selectbox(
            "Language / ಭಾಷೆ / भाषा",
            options=list(SUPPORTED_LANGUAGES),
            index=list(SUPPORTED_LANGUAGES).index(st.session_state["lang"]) if st.session_state["lang"] in SUPPORTED_LANGUAGES else 0,
            format_func=lambda code: LANGUAGE_LABELS.get(code, code),
        )
        st.session_state["lang"] = lang

        if is_logged_in:
            st.markdown(f'Role: <span class="role-pill">{active_role.upper()}</span>', unsafe_allow_html=True)
            st.caption("Workers see all 4 pages with limited privileges; Owner controls cost, profit & backups.")
            if is_owner:
                st.divider()
                st.subheader("💾 Owner Backup & Restore")
                payload = json.dumps(shops[active_id], indent=2, ensure_ascii=False)
                st.download_button("⬇️ Backup Shop JSON", payload, f"{active_id}_backup.json", "application/json", use_container_width=True)
                uploaded = st.file_uploader("Restore Backup (.json)", type=["json"])
                if uploaded is not None:
                    try:
                        restored = json.loads(uploaded.getvalue().decode("utf-8"))
                        if isinstance(restored, dict) and isinstance(restored.get("items", []), list):
                            with shop_lock(active_id):
                                fresh = ensure_demo_shop(load_all_data())
                                existing = fresh["shops"].get(active_id, {})
                                restored["owner_password_hash"] = existing.get("owner_password_hash", hash_secret("owner123"))
                                restored["user_password_hash"] = existing.get("user_password_hash", hash_secret("demo123"))
                                fresh["shops"][active_id] = restored
                                ok, msg = save_all_data(fresh)
                            if ok:
                                st.success("Backup restored.")
                                st.rerun()
                            st.error(msg)
                        else:
                            st.error("Invalid backup structure.")
                    except Exception as exc:
                        st.error(f"JSON error: {exc}")
            if st.button("Logout", use_container_width=True):
                st.session_state["active_shop_id"] = ""
                st.session_state["active_role"] = ""
                st.session_state["cart"] = []
                st.rerun()
        else:
            st.caption("Demo Owner: `demo_shop` / `owner123`")
            st.caption("Demo User: `demo_shop` / `demo123`")

    render_banner(get_text(lang, "app_title"), get_text(lang, "app_subtitle"))

    if not is_logged_in:
        render_feature_cards()
        st.write("")
        if st.button(f"🚀 {get_text(lang, 'demo_cta')} (User View)", type="primary", use_container_width=True):
            st.session_state["active_shop_id"] = "demo_shop"
            st.session_state["active_role"] = "user"
            st.session_state["cart"] = []
            st.rerun()

        col_login, col_reg = st.columns(2)
        with col_login:
            st.subheader(f"🔐 {get_text(lang, 'owner_login')}")
            uid = normalize_shop_id(st.text_input(get_text(lang, "user_id"), value="demo_shop"))
            role_choice = st.selectbox(
                "Sign in as",
                options=["owner", "user"],
                format_func=lambda r: "Shop Owner (Full + Cost/Profit/Backup)" if r == "owner" else "User / Worker (All Tabs, No Cost/Profit/Backup)",
            )
            pwd = st.text_input(get_text(lang, "password"), type="password")
            if st.button(get_text(lang, "open_shop"), use_container_width=True):
                shop = shops.get(uid)
                if shop and verify_role_password(shop, role_choice, pwd):
                    st.session_state["active_shop_id"] = uid
                    st.session_state["active_role"] = role_choice
                    st.session_state["cart"] = []
                    st.rerun()
                st.error("Invalid shop ID, role, or password.")

        with col_reg:
            st.subheader("📝 Create Private Shop Account")
            with st.form("register_shop_form"):
                shop_name = st.text_input("Shop Name", placeholder="Vijayanagara Kirani Store")
                contact = st.text_input("Phone or Gmail", placeholder="9876543210")
                new_uid_raw = st.text_input("Choose Unique User ID", placeholder="vijay_store")
                owner_pwd = st.text_input("Owner Password (4+ chars)", type="password")
                staff_pwd = st.text_input("User/Worker Password (optional)", type="password")
                if st.form_submit_button("Register Private Workspace", use_container_width=True):
                    new_uid = normalize_shop_id(new_uid_raw)
                    if not shop_name.strip() or not new_uid or len(owner_pwd) < 4:
                        st.warning("Enter shop name, valid user ID, and owner password (4+ chars).")
                    elif new_uid in shops:
                        st.error("That User ID is already taken.")
                    else:
                        with shop_lock(new_uid):
                            fresh = ensure_demo_shop(load_all_data())
                            fresh["shops"][new_uid] = {
                                "name": shop_name.strip(),
                                "owner": shop_name.strip(),
                                "contact": contact.strip(),
                                "owner_password_hash": hash_secret(owner_pwd),
                                "user_password_hash": hash_secret(staff_pwd) if staff_pwd else hash_secret(owner_pwd),
                                "items": default_items(),
                                "sales": [],
                            }
                            ok, msg = save_all_data(fresh)
                        if ok:
                            st.session_state["active_shop_id"] = new_uid
                            st.session_state["active_role"] = "owner"
                            st.rerun()
                        st.error(msg)
        return

    shop = shops[active_id]
    items: List[Dict[str, Any]] = shop.setdefault("items", [])
    sales: List[Dict[str, Any]] = shop.setdefault("sales", [])

    st.subheader(f"🏪 {shop.get('name', active_id)}")

    # Identical 4 tabs for BOTH Owner and User; privileges are enforced inside each tab.
    tab_pos, tab_stock, tab_expiry, tab_reports = st.tabs(
        [
            get_text(lang, "pos_billing"),
            get_text(lang, "stockroom"),
            get_text(lang, "expiry_guard"),
            get_text(lang, "profit_analytics"),
        ]
    )

    with tab_pos:
        if not items:
            st.info("No items yet. Add items in Stockroom & Catalog.")
        else:
            skus = [str(it.get("sku", "")) for it in items]
            labels = [
                f"{CATEGORY_ICONS.get(str(it.get('category', 'General')), '📦')} {it.get('sku')} — {it.get('name')} (₹{float(it.get('price', 0.0)):.2f}, qty {int(it.get('qty', 0))})"
                for it in items
            ]
            c_pick, c_qty, c_add = st.columns([3, 1, 1])
            selected_sku = c_pick.selectbox("Select Item", options=skus, format_func=lambda s: labels[skus.index(s)])
            current = next((it for it in items if str(it.get("sku", "")) == selected_sku), items[0])
            avail = int(current.get("qty", 0))
            qty = c_qty.number_input("Qty", min_value=1, max_value=max(1, avail), value=1)
            if c_add.button("Add to Bill", use_container_width=True, disabled=avail < 1):
                cart: List[Dict[str, Any]] = st.session_state["cart"]
                existing = next((c for c in cart if c["sku"] == selected_sku), None)
                new_qty = min(avail, (existing["qty"] if existing else 0) + int(qty))
                if existing:
                    existing["qty"] = new_qty
                else:
                    cart.append({"sku": selected_sku, "name": current.get("name", ""), "price": float(current.get("price", 0.0)), "qty": int(qty)})
                st.rerun()

            render_sku_tile(current)

            cart = st.session_state.get("cart", [])
            if cart:
                st.markdown("#### Current Bill Cart")
                st.dataframe(cart, use_container_width=True)
                bill_total = sum(float(c["price"]) * int(c["qty"]) for c in cart)
                b1, b2 = st.columns(2)
                if b1.button("✅ Complete & Record Bill", type="primary", use_container_width=True):
                    with shop_lock(active_id):
                        fresh = ensure_demo_shop(load_all_data())
                        f_shop = fresh["shops"][active_id]
                        f_items = f_shop.setdefault("items", [])
                        by_sku = {str(it.get("sku", "")): it for it in f_items}
                        for line in cart:
                            target = by_sku.get(line["sku"])
                            if not target or int(target.get("qty", 0)) < int(line["qty"]):
                                st.error(f"Insufficient stock for {line['name']}.")
                                return
                        now_str = datetime.now().isoformat(timespec="seconds")
                        for line in cart:
                            target = by_sku[line["sku"]]
                            target["qty"] = int(target.get("qty", 0)) - int(line["qty"])
                            total = float(target.get("price", 0.0)) * int(line["qty"])
                            profit = (float(target.get("price", 0.0)) - float(target.get("cost", 0.0))) * int(line["qty"])
                            f_shop.setdefault("sales", []).append(
                                {
                                    "time": now_str,
                                    "sku": target.get("sku", ""),
                                    "name": target.get("name", ""),
                                    "qty": int(line["qty"]),
                                    "total": total,
                                    "profit": profit,
                                    "recorded_by": active_role,
                                }
                            )
                        ok, msg = save_all_data(fresh)
                    if ok:
                        st.session_state["cart"] = []
                        st.success(f"Bill saved: ₹{bill_total:.2f}")
                        st.rerun()
                    st.error(msg)
                if b2.button("Clear Cart", use_container_width=True):
                    st.session_state["cart"] = []
                    st.rerun()

    with tab_stock:
        st.markdown("#### Add or Restock Item (Owner & Worker)")
        with st.form("add_stock_form", clear_on_submit=True):
            c1, c2, c3, c4 = st.columns(4)
            sku = c1.text_input("SKU", placeholder="SKU-104")
            name = c2.text_input("Item Name", placeholder="Sugar 1kg")
            category = c3.selectbox("Category", options=list(CATEGORY_ICONS.keys()))
            expiry = c4.text_input("Expiry (YYYY-MM-DD)", value="2027-12-31")
            c5, c6, c7 = st.columns(3)
            price = c5.number_input("Sell Price (₹)", min_value=0.0, value=50.0, step=1.0)
            qty = c6.number_input("Add Qty", min_value=1, value=10, step=1)
            image_url = c7.text_input("Image URL (optional)", placeholder="https://...")
            cost = st.number_input("Cost Price (₹) — Owner Only", min_value=0.0, value=40.0, step=1.0) if is_owner else None
            if st.form_submit_button("Save to Stockroom"):
                if sku.strip() and name.strip():
                    with shop_lock(active_id):
                        fresh = ensure_demo_shop(load_all_data())
                        f_items = fresh["shops"][active_id].setdefault("items", [])
                        existing = next((it for it in f_items if str(it.get("sku", "")).lower() == sku.strip().lower()), None)
                        if existing:
                            existing["qty"] = int(existing.get("qty", 0)) + int(qty)
                            existing["price"] = float(price)
                            existing["category"] = category
                            existing["expiry"] = expiry.strip() or existing.get("expiry", "2027-12-31")
                            if image_url.strip():
                                existing["image_url"] = image_url.strip()
                            if is_owner and cost is not None:
                                existing["cost"] = float(cost)
                        else:
                            f_items.append(
                                {
                                    "sku": sku.strip(),
                                    "name": name.strip(),
                                    "category": category,
                                    "price": float(price),
                                    "cost": float(cost) if (is_owner and cost is not None) else round(float(price) * 0.8, 2),
                                    "qty": int(qty),
                                    "expiry": expiry.strip() or "2027-12-31",
                                    "image_url": image_url.strip(),
                                }
                            )
                        ok, msg = save_all_data(fresh)
                    if ok:
                        st.success("Stockroom updated.")
                        st.rerun()
                    st.error(msg)

        catalog_rows = [
            {
                "icon": CATEGORY_ICONS.get(str(it.get("category", "General")), "📦"),
                "sku": it.get("sku"),
                "name": it.get("name"),
                "category": it.get("category", "General"),
                "price": float(it.get("price", 0.0)),
                "qty": int(it.get("qty", 0)),
                **({"cost": float(it.get("cost", 0.0))} if is_owner else {}),
            }
            for it in items
        ]
        st.dataframe(catalog_rows, use_container_width=True)

    with tab_expiry:
        if not items:
            st.info("No items to monitor.")
        else:
            rows = []
            for it in items:
                exp_raw = str(it.get("expiry", "N/A"))
                days = _days_until_expiry(exp_raw)
                status = "Check date" if days is None else ("Expired" if days < 0 else ("≤ 30 days" if days <= 30 else "OK"))
                rows.append({"sku": it.get("sku"), "name": it.get("name"), "qty": int(it.get("qty", 0)), "expiry": exp_raw, "days_left": days, "status": status})
            st.dataframe(rows, use_container_width=True)

    with tab_reports:
        revenue = sum(float(s.get("total", 0.0)) for s in sales)
        if is_owner:
            profit = sum(float(s.get("profit", 0.0)) for s in sales)
            margin = (profit / revenue * 100.0) if revenue > 0 else 0.0
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Bills", len(sales))
            m2.metric("Revenue", f"₹{revenue:.2f}")
            m3.metric("Net Profit", f"₹{profit:.2f}")
            m4.metric("Margin", f"{margin:.1f}%")
            st.dataframe(sales, use_container_width=True)
        else:
            m1, m2 = st.columns(2)
            m1.metric("Bills Recorded", len(sales))
            m2.metric("Total Billed", f"₹{revenue:.2f}")
            st.info("Cost prices, profit margins, and JSON backups are restricted to the Shop Owner.")
            safe_sales = [
                {"time": s.get("time", ""), "sku": s.get("sku", ""), "name": s.get("name", ""), "qty": int(s.get("qty", 0)), "total": float(s.get("total", 0.0))}
                for s in sales
            ]
            st.dataframe(safe_sales, use_container_width=True)


if __name__ == "__main__":
    main()
