import json
from datetime import datetime
from typing import Any, Dict, List

import streamlit as st

from languages import LANGUAGE_LABELS, SUPPORTED_LANGUAGES, get_text
from storage_engine import (
    load_all_data,
    normalize_shop_id,
    save_all_data,
    shop_lock,
)

st.set_page_config(
    page_title="SmartShop Manager v2",
    page_icon="🏪",
    layout="wide",
)


def _seed_demo_shop(data: Dict[str, Any]) -> Dict[str, Any]:
    shops = data.setdefault("shops", {})
    if "demo_shop" not in shops:
        shops["demo_shop"] = {
            "name": "Chandralekha General Store",
            "owner": "Demo Owner",
            "password": "demo123",
            "items": [
                {"sku": "SKU-101", "name": "Toor Dal 1kg", "price": 145.0, "cost": 120.0, "qty": 18},
                {"sku": "SKU-102", "name": "Bath Soap Pack", "price": 90.0, "cost": 70.0, "qty": 24},
            ],
            "sales": [],
        }
    return data


def _init_session() -> None:
    st.session_state.setdefault("lang", "en")
    st.session_state.setdefault("active_shop_id", "")


def main() -> None:
    _init_session()
    data = _seed_demo_shop(load_all_data())

    lang = st.selectbox(
        "Language / ಭಾಷೆ / भाषा",
        options=list(SUPPORTED_LANGUAGES),
        index=list(SUPPORTED_LANGUAGES).index(st.session_state["lang"]),
        format_func=lambda code: LANGUAGE_LABELS.get(code, code),
    )
    st.session_state["lang"] = lang

    st.title(get_text(lang, "app_title"))
    st.caption(get_text(lang, "app_subtitle"))

    with st.sidebar:
        st.subheader(get_text(lang, "backup_json"))
        shop_id = st.session_state.get("active_shop_id", "")
        if shop_id and shop_id in data.get("shops", {}):
            payload = json.dumps(data["shops"][shop_id], indent=2, ensure_ascii=False)
            st.download_button(
                label=get_text(lang, "backup_json"),
                data=payload,
                file_name=f"{shop_id}_backup.json",
                mime="application/json",
            )
            uploaded = st.file_uploader(get_text(lang, "restore_json"), type=["json"])
            if uploaded is not None:
                try:
                    restored = json.loads(uploaded.getvalue().decode("utf-8"))
                    if isinstance(restored, dict):
                        with shop_lock(shop_id):
                            fresh = _seed_demo_shop(load_all_data())
                            fresh["shops"][shop_id] = restored
                            ok, msg = save_all_data(fresh)
                        if ok:
                            st.success("Backup restored.")
                            st.rerun()
                        else:
                            st.error(msg)
                except Exception as exc:
                    st.error(f"Invalid backup file: {exc}")

            if st.button("Logout"):
                st.session_state["active_shop_id"] = ""
                st.rerun()

    active_id = st.session_state.get("active_shop_id", "")
    shops: Dict[str, Any] = data.get("shops", {})

    if not active_id or active_id not in shops:
        col_demo, col_login = st.columns(2)
        with col_demo:
            if st.button(get_text(lang, "demo_cta"), type="primary", use_container_width=True):
                st.session_state["active_shop_id"] = "demo_shop"
                save_all_data(data)
                st.rerun()

        with col_login:
            st.subheader(get_text(lang, "owner_login"))
            uid_raw = st.text_input(get_text(lang, "user_id"), value="demo_shop")
            pwd = st.text_input(get_text(lang, "password"), type="password")
            if st.button(get_text(lang, "open_shop"), use_container_width=True):
                uid = normalize_shop_id(uid_raw)
                shop = shops.get(uid)
                if shop and shop.get("password") == pwd:
                    st.session_state["active_shop_id"] = uid
                    st.rerun()
                else:
                    st.error("Invalid shop ID or password.")
        return

    shop = shops[active_id]
    st.subheader(f"🏪 {shop.get('name', active_id)}")

    tab_pos, tab_stock, tab_sales = st.tabs(
        [
            get_text(lang, "pos_billing"),
            get_text(lang, "stockroom"),
            get_text(lang, "profit_analytics"),
        ]
    )

    items: List[Dict[str, Any]] = shop.setdefault("items", [])
    sales: List[Dict[str, Any]] = shop.setdefault("sales", [])

    with tab_pos:
        if not items:
            st.info("No items in stock yet. Add one in Inventory & Stockroom.")
        else:
            names = [f"{it['sku']} - {it['name']} (₹{it['price']}, qty {it['qty']})" for it in items]
            idx = st.selectbox("Select Item", range(len(items)), format_func=lambda i: names[i])
            qty = st.number_input("Quantity", min_value=1, max_value=max(1, int(items[idx]["qty"])), value=1)
            if st.button("Record Sale", type="primary"):
                if int(items[idx]["qty"]) >= qty:
                    with shop_lock(active_id):
                        fresh = _seed_demo_shop(load_all_data())
                        target_item = fresh["shops"][active_id]["items"][idx]
                        target_item["qty"] = int(target_item["qty"]) - int(qty)
                        total = float(target_item["price"]) * int(qty)
                        profit = (float(target_item["price"]) - float(target_item.get("cost", 0.0))) * int(qty)
                        fresh["shops"][active_id]["sales"].append(
                            {
                                "time": datetime.now().isoformat(timespec="seconds"),
                                "sku": target_item["sku"],
                                "name": target_item["name"],
                                "qty": int(qty),
                                "total": total,
                                "profit": profit,
                            }
                        )
                        ok, msg = save_all_data(fresh)
                    if ok:
                        st.success(f"Recorded sale: ₹{total:.2f}")
                        st.rerun()
                    else:
                        st.error(msg)
                else:
                    st.warning("Insufficient stock.")

    with tab_stock:
        with st.form("add_item_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            sku = c1.text_input("SKU", placeholder="SKU-103")
            name = c2.text_input("Item Name", placeholder="Sugar 1kg")
            c3, c4, c5 = st.columns(3)
            price = c3.number_input("Sell Price (₹)", min_value=0.0, value=50.0, step=1.0)
            cost = c4.number_input("Cost Price (₹)", min_value=0.0, value=40.0, step=1.0)
            qty = c5.number_input("Opening Qty", min_value=0, value=10, step=1)
            if st.form_submit_button("Add / Update Item"):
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
                            }
                        )
                        ok, msg = save_all_data(fresh)
                    if ok:
                        st.success("Item saved.")
                        st.rerun()
                    else:
                        st.error(msg)
        st.dataframe(items, use_container_width=True)

    with tab_sales:
        revenue = sum(float(s.get("total", 0.0)) for s in sales)
        profit = sum(float(s.get("profit", 0.0)) for s in sales)
        m1, m2, m3 = st.columns(3)
        m1.metric("Bills", len(sales))
        m2.metric("Revenue", f"₹{revenue:.2f}")
        m3.metric("Profit", f"₹{profit:.2f}")
        st.dataframe(sales, use_container_width=True)


if __name__ == "__main__":
    main()
