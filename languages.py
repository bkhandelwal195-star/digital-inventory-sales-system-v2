from typing import Dict, Tuple

LANG: Dict[str, Dict[str, str]] = {
    "en": {
        "title": "SmartShop Inventory & Sales Manager",
        "subtitle": "Simple Billing, Live Stock, Expiry Alerts & Profit Analytics",
        "tab_counter": "Owner Counter",
        "tab_billing": "POS Billing Desk",
        "tab_shelves": "Stockroom & Shelves",
        "tab_promo": "AI Promo Studio",
        "logout": "Logout",
        "rev": "Total Revenue",
        "prof": "True Net Profit",
        "saved": "Saved Expiry Value",
        "low": "Low Stock Alerts",
        "backup_json": "Backup Shop JSON",
        "restore_json": "Restore Backup (.json)",
        "demo_cta": "Enter 1-Click Demo Shop",
        "owner_login": "Workspace Login",
        "user_id": "Unique User ID",
        "password": "Password",
        "open_shop": "Open Workspace",
    },
    "kn": {
        "title": "ಸ್ಮಾರ್ಟ್‌ಶಾಪ್ ದಾಸ್ತಾನು ಮತ್ತು ಮಾರಾಟ ನಿರ್ವಾಹಕ",
        "subtitle": "ಸುಲಭ ಬಿಲ್ಲಿಂಗ್, ಲೈವ್ ಸ್ಟಾಕ್ ಮತ್ತು ಲಾಭದ ವಿವರ",
        "tab_counter": "ಮಾಲೀಕರ ಕೌಂಟರ್",
        "tab_billing": "ಬಿಲ್ಲಿಂಗ್ ಡೆಸ್ಕ್",
        "tab_shelves": "ದಾಸ್ತಾನು ಕೊಠಡಿ",
        "tab_promo": "ಪ್ರೋಮೋ ಸ್ಟುಡಿಯೋ",
        "logout": "ಲಾಗ್ ಔಟ್",
        "rev": "ಒಟ್ಟು ಮಾರಾಟ",
        "prof": "ನಿವ್ವಳ ಲಾಭ",
        "saved": "ಉಳಿಸಿದ ಅವಧಿ ಮೌಲ್ಯ",
        "low": "ಕಡಿಮೆ ಸ್ಟಾಕ್ ಎಚ್ಚರಿಕೆ",
        "backup_json": "ಶಾಪ್ JSON ಬ್ಯಾಕಪ್",
        "restore_json": "ಬ್ಯಾಕಪ್ ಮರುಸ್ಥಾಪಿಸಿ (.json)",
        "demo_cta": "1-ಕ್ಲಿಕ್ ಡೆಮೊ ಶಾಪ್ ತೆರೆಯಿರಿ",
        "owner_login": "ವರ್ಕ್‌ಸ್ಪೇಸ್ ಲಾಗಿನ್",
        "user_id": "ಬಳಕೆದಾರ ID",
        "password": "ಪಾಸ್‌ವರ್ಡ್",
        "open_shop": "ಶಾಪ್ ತೆರೆಯಿರಿ",
    },
    "hi": {
        "title": "स्मार्टशॉप इन्वेंटरी और सेल्स मैनेजर",
        "subtitle": "आसान बिलिंग, लाइव स्टॉक और मुनाफा रिपोर्ट",
        "tab_counter": "ओनर काउंटर",
        "tab_billing": "बिलिंग डेस्क",
        "tab_shelves": "स्टॉक और शेल्फ",
        "tab_promo": "प्रोमो स्टूडियो",
        "logout": "लॉग आउट",
        "rev": "कुल बिक्री",
        "prof": "शुद्ध मुनाफा",
        "saved": "बचाया गया एक्सपायरी स्टॉक",
        "low": "कम स्टॉक अलर्ट",
        "backup_json": "शॉप JSON बैकअप",
        "restore_json": "बैकअप रीस्टोर करें (.json)",
        "demo_cta": "1-क्लिक डेमो शॉप खोलें",
        "owner_login": "वर्कस्पेस लॉगिन",
        "user_id": "यूज़र ID",
        "password": "पासवर्ड",
        "open_shop": "शॉप खोलें",
    },
}

SUPPORTED_LANGUAGES: Tuple[str, ...] = tuple(LANG.keys())

LANGUAGE_LABELS: Dict[str, str] = {
    "en": "English",
    "kn": "ಕನ್ನಡ (Kannada)",
    "hi": "हिन्दी (Hindi)",
}

_ALIASES: Dict[str, str] = {
    "app_title": "title",
    "app_subtitle": "subtitle",
    "pos_billing": "tab_billing",
    "stockroom": "tab_shelves",
    "expiry_guard": "tab_promo",
    "profit_analytics": "tab_counter",
}


def get_text(lang: str, key: str) -> str:
    code = lang if lang in LANG else "en"
    resolved = _ALIASES.get(key, key)
    value = LANG[code].get(resolved)
    if value:
        return value
    return LANG["en"].get(resolved, key)


def t(key: str, lang: str = "en") -> str:
    return get_text(lang, key)
