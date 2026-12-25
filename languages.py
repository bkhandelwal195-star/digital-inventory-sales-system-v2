from typing import Dict

SUPPORTED_LANGUAGES = ("en", "kn", "hi")

LANGUAGE_LABELS: Dict[str, str] = {
    "en": "English",
    "kn": "ಕನ್ನಡ (Kannada)",
    "hi": "हिन्दी (Hindi)",
}

TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "en": {
        "app_title": "SmartShop Inventory & Sales Manager",
        "app_subtitle": "Simple Billing, Live Stock, Expiry Alerts & Profit Analytics",
        "demo_cta": "Enter 1-Click Demo Shop (Chandralekha General Store)",
        "owner_login": "Shop Owner Login",
        "user_id": "Unique User ID",
        "password": "Password",
        "open_shop": "Open My Private Shop",
        "backup_json": "Backup Shop JSON",
        "restore_json": "Restore Backup (.json)",
        "reset_demo": "Reset Demo State",
        "promo_studio": "AI Promo Studio",
        "pos_billing": "Multi-Item POS",
        "stockroom": "Inventory & Stockroom",
        "expiry_guard": "Expiry Guard",
        "profit_analytics": "Profit Analytics",
    },
    "kn": {
        "app_title": "ಸ್ಮಾರ್ಟ್‌ಶಾಪ್ ದಾಸ್ತು ಮತ್ತು ಮಾರಾಟ ನಿರ್ವಾಹಕ",
        "app_subtitle": "ಸುಲಭ ಬಿಲ್ಲಿಂಗ್, ಲೈವ್ ಸ್ಟಾಕ್, ಅವಧಿ ಎಚ್ಚರಿಕೆ ಮತ್ತು ಲಾಭ ವಿಶ್ಲೇಷಣೆ",
        "demo_cta": "ಒಂದು ಕ್ಲಿಕ್ ಡೆಮೊ ಶಾಪ್ ತೆರೆಯಿರಿ",
        "owner_login": "ಅಂಗಡಿ ಮಾಲೀಕರ ಲಾಗಿನ್",
        "user_id": "ವಿಶೇಷ ಬಳಕೆದಾರ ಐಡಿ",
        "password": "ಪಾಸ್‌ವರ್ಡ್",
        "open_shop": "ನನ್ನ ಖಾಸಗಿ ಅಂಗಡಿ ತೆರೆಯಿರಿ",
        "backup_json": "ಶಾಪ್ JSON ಬ್ಯಾಕಪ್",
        "restore_json": "ಬ್ಯಾಕಪ್ ಮರುಸ್ಥಾಪಿಸಿ (.json)",
        "reset_demo": "ಡೆಮೊ ಸ್ಥಿತಿ ಮರುಹೊಂದಿಸಿ",
        "promo_studio": "AI ಪ್ರೋಮೋ ಸ್ಟುಡಿಯೋ",
        "pos_billing": "ಮಲ್ಟಿ-ಐಟಂ POS",
        "stockroom": "ದಾಸ್ತು ಮತ್ತು ಸ್ಟಾಕ್‌ರೂಮ್",
        "expiry_guard": "ಅವಧಿ ರಕ್ಷಕ",
        "profit_analytics": "ಲಾಭ ವಿಶ್ಲೇಷಣೆ",
    },
    "hi": {
        "app_title": "स्मार्टशॉप इन्वेंटरी और सेल्स मैनेजर",
        "app_subtitle": "आसान बिलिंग, लाइव स्टॉक, एक्सपायरी अलर्ट और प्रॉफिट एनालिटिक्स",
        "demo_cta": "1-क्लिक डेमो शॉप खोलें",
        "owner_login": "दुकान मालिक लॉगिन",
        "user_id": "यूनिक यूज़र ID",
        "password": "पासवर्ड",
        "open_shop": "मेरी प्राइवेट शॉप खोलें",
        "backup_json": "शॉप JSON बैकअप",
        "restore_json": "बैकअप रिस्टोर करें (.json)",
        "reset_demo": "डेमो स्टेट रीसेट करें",
        "promo_studio": "AI प्रोमो स्टूडियो",
        "pos_billing": "मल्टी-आइटम POS",
        "stockroom": "इन्वेंटरी और स्टॉक रूम",
        "expiry_guard": "एक्सपायरी गार्ड",
        "profit_analytics": "प्रॉफिट एनालिटिक्स",
    },
}


def get_text(lang: str, key: str, default: str = "") -> str:
    code = lang if lang in TRANSLATIONS else "en"
    bundle = TRANSLATIONS.get(code, TRANSLATIONS["en"])
    if key in bundle:
        return bundle[key]
    if key in TRANSLATIONS["en"]:
        return TRANSLATIONS["en"][key]
    return default or key
