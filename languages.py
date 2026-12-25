from typing import Dict, Tuple

SUPPORTED_LANGUAGES: Tuple[str, ...] = ("en", "kn", "hi")

LANGUAGE_LABELS: Dict[str, str] = {
    "en": "English",
    "kn": "ಕನ್ನಡ (Kannada)",
    "hi": "हिन्दी (Hindi)",
}

_TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "en": {
        "app_title": "SmartShop Inventory & Sales Manager",
        "app_subtitle": "Simple Billing, Live Stock, Expiry Alerts & Profit Analytics",
        "demo_cta": "Enter 1-Click Demo Shop (Chandralekha General Store)",
        "owner_login": "Workspace Login",
        "user_id": "Unique User ID",
        "password": "Password",
        "open_shop": "Open Workspace",
        "pos_billing": "Multi-Item POS",
        "stockroom": "Stockroom & Catalog",
        "expiry_guard": "Expiry Guard",
        "profit_analytics": "Profit & Reports",
        "backup_json": "Backup Shop JSON",
        "restore_json": "Restore Backup (.json)",
    },
    "kn": {
        "app_title": "ಸ್ಮಾರ್ಟ್‌ಶಾಪ್ ದಾಸ್ತು ಮತ್ತು ಮಾರಾಟ ನಿರ್ವಹಣೆ",
        "app_subtitle": "ಸುಲಭ ಬಿಲ್ಲಿಂಗ್, ಲೈವ್ ಸ್ಟಾಕ್, ಅವಧಿ ಎಚ್ಚರಿಕೆ ಮತ್ತು ಲಾಭ ವಿಶ್ಲೇಷಣೆ",
        "demo_cta": "1-ಕ್ಲಿಕ್ ಡೆಮೊ ಅಂಗಡಿ ತೆರೆಯಿರಿ (ಚಂದ್ರಲೇಖ ಜನರಲ್ ಸ್ಟೋರ್)",
        "owner_login": "ವರ್ಕ್‌ಸ್ಪೇಸ್ ಲಾಗಿನ್",
        "user_id": "ವಿಶೇಷ ಬಳಕೆದಾರ ಐಡಿ",
        "password": "ಪಾಸ್‌ವರ್ಡ್",
        "open_shop": "ಅಂಗಡಿ ತೆರೆಯಿರಿ",
        "pos_billing": "ಮಲ್ಟಿ-ಐಟಂ POS",
        "stockroom": "ಸ್ಟಾಕ್‌ರೂಮ್ ಮತ್ತು ಕ್ಯಾಟಲಾಗ್",
        "expiry_guard": "ಅವಧಿ ರಕ್ಷಕ",
        "profit_analytics": "ಲಾಭ ಮತ್ತು ವರದಿ",
        "backup_json": "JSON ಬ್ಯಾಕಪ್",
        "restore_json": "ಬ್ಯಾಕಪ್ ಮರುಸ್ಥಾಪಿಸಿ (.json)",
    },
    "hi": {
        "app_title": "स्मार्टशॉप इन्वेंटरी और सेल्स मैनेजर",
        "app_subtitle": "आसान बिलिंग, लाइव स्टॉक, एक्सपायरी अलर्ट और प्रॉफिट एनालिटिक्स",
        "demo_cta": "1-क्लिक डेमो शॉप खोलें (चंद्रलेखा जनरल स्टोर)",
        "owner_login": "वर्कस्पेस लॉगिन",
        "user_id": "यूनिक यूज़र ID",
        "password": "पासवर्ड",
        "open_shop": "वर्कस्पेस खोलें",
        "pos_billing": "मल्टी-आइटम POS",
        "stockroom": "स्टॉकरूम और कैटलॉग",
        "expiry_guard": "एक्सपायरी गार्ड",
        "profit_analytics": "प्रॉफिट और रिपोर्ट्स",
        "backup_json": "JSON बैकअप",
        "restore_json": "बैकअप रिस्टोर करें (.json)",
    },
}


def get_text(lang: str, key: str) -> str:
    code = lang if lang in _TRANSLATIONS else "en"
    return _TRANSLATIONS[code].get(key) or _TRANSLATIONS["en"].get(key, key)
