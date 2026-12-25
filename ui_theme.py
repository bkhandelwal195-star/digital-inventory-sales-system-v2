from typing import Any, Dict, List, Tuple
import streamlit as st

CUSTOM_CSS = """
<style>
.hero-banner {
    background: linear-gradient(120deg, #991b1b 0%, #7f1d1d 55%, #1e293b 100%);
    color: #ffffff;
    padding: 1.2rem 1.4rem;
    border-radius: 14px;
    margin-bottom: 1rem;
    box-shadow: 0 6px 18px rgba(15, 23, 42, 0.14);
}
.hero-banner h1 { color: #ffffff; margin: 0 0 0.25rem 0; font-size: 1.7rem; }
.hero-banner p { color: #fee2e2; margin: 0; font-size: 0.95rem; }
.feature-card {
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-top: 4px solid #b91c1c;
    border-radius: 12px;
    padding: 0.9rem 1rem;
    height: 100%;
}
.feature-card .icon { font-size: 1.35rem; }
.feature-card .title { font-weight: 700; color: #0f172a; margin-top: 0.2rem; }
.feature-card .desc { font-size: 0.85rem; color: #475569; }
.sku-tile {
    background: #f8fafc;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    padding: 0.65rem 0.85rem;
    margin: 0.5rem 0 0.75rem 0;
}
.role-pill {
    display: inline-block;
    padding: 0.2rem 0.65rem;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 700;
    background: #fee2e2;
    color: #991b1b;
}
</style>
"""

CATEGORY_ICONS: Dict[str, str] = {
    "Grocery": "🌾",
    "Personal Care": "🧼",
    "Beverages": "🥤",
    "Snacks": "🍪",
    "General": "📦",
}


def render_banner(title: str, subtitle: str) -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    st.markdown(
        f'<div class="hero-banner"><h1>🏪 {title}</h1><p>{subtitle}</p></div>',
        unsafe_allow_html=True,
    )


def render_feature_cards() -> None:
    cards: List[Tuple[str, str, str]] = [
        ("🖼️", "Visual Catalog", "SKU thumbnails, category icons & live stock."),
        ("🧾", "Multi-Item POS", "Cart billing, receipts & stock deduction."),
        ("⏳", "Expiry Guard", "Alerts for ≤30d items & expired batches."),
        ("📈", "Profit & Backup", "Owner margins, reports & JSON safety."),
    ]
    cols = st.columns(4)
    for col, (icon, title, desc) in zip(cols, cards):
        col.markdown(
            f'<div class="feature-card"><div class="icon">{icon}</div>'
            f'<div class="title">{title}</div><div class="desc">{desc}</div></div>',
            unsafe_allow_html=True,
        )


def render_sku_tile(item: Dict[str, Any]) -> None:
    cat = str(item.get("category", "General"))
    icon = CATEGORY_ICONS.get(cat, "📦")
    st.markdown(
        f'<div class="sku-tile"><strong>{icon} {item.get("sku", "")} — {item.get("name", "")}</strong><br/>'
        f'<span style="color:#475569;font-size:0.85rem;">Category: {cat} · Price: ₹{float(item.get("price", 0.0)):.2f} · Qty: {int(item.get("qty", 0))}</span></div>',
        unsafe_allow_html=True,
    )
    img_url = str(item.get("image_url", "")).strip()
    if img_url.startswith(("http://", "https://")):
        try:
            st.image(img_url, width=110)
        except Exception:
            pass
