from typing import Dict

SUPPORTED_LANGUAGES = ("en", "kn", "hi")

LANGUAGE_LABELS: Dict[str, str] = {
    "en": "English",
    "kn": "ಕನ್ನಡ (Kannada)",
    "hi": "हिन्दी (Hindi)",
}

_TEXT: Dict[str, Dict[str, str]] = {
    "en": {
        "title": "SmartShop Inventory & Sales Manager",
        "subtitle": "Simple Billing, Live Stock, Expiry Alerts & Profit Analytics",
        "demo_cta": "Enter 1-Click Demo Shop",
        "owner_login": "Workspace Login",
        "user_id": "Shop / User ID",
        "password": "Password / PIN",
        "backup_json": "Backup Shop JSON",
        "restore_json": "Restore Backup (.json)",
        "logout": "Logout",
        "tab_counter": "Owner Counter",
        "tab_billing": "POS Billing Desk",
        "tab_shelves": "Stockroom & Shelves",
        "tab_promo": "AI Promo Studio",
        "rev": "Total Revenue",
        "prof": "Gross Profit",
        "saved": "Expiry Guard Value",
        "low": "Low Stock Alerts",
    },
    "kn": {
        "title": "ಸ್ಮಾರ್ಟ್‌ಶಾಪ್ ದಾಸ್ತಾನು ಮತ್ತು ಮಾರಾಟ ನಿರ್ವಹಣೆ",
        "subtitle": "ಸುಲಭ ಬಿಲ್ಲಿಂಗ್, ಲೈವ್ ಸ್ಟಾಕ್, ಅವಧಿ ಎಚ್ಚರಿಕೆ ಮತ್ತು ಲಾಭ ವಿಶ್ಲೇಷಣೆ",
        "demo_cta": "1-ಕ್ಲಿಕ್ ಡೆಮೊ ಅಂಗಡಿ ಪ್ರವೇಶಿಸಿ",
        "owner_login": "ಅಂಗಡಿ ಲಾಗಿನ್",
        "user_id": "ಶಾಪ್ / ಬಳಕೆದಾರ ID",
        "password": "ಪಾಸ್‌ವರ್ಡ್ / PIN",
        "backup_json": "ಶಾಪ್ JSON ಬ್ಯಾಕಪ್",
        "restore_json": "ಬ್ಯಾಕಪ್ ಮರುಸ್ಥಾಪಿಸಿ (.json)",
        "logout": "ಲಾಗ್ ಔಟ್",
        "tab_counter": "ಕೌಂಟರ್ ಸಾರಾಂಶ",
        "tab_billing": "POS ಬಿಲ್ಲಿಂಗ್",
        "tab_shelves": "ದಾಸ್ತಾನು ಕೊಠಡಿ",
        "tab_promo": "ಪ್ರೊಮೊ ಸ್ಟುಡಿಯೋ",
        "rev": "ಒಟ್ಟು ಆದಾಯ",
        "prof": "ಒಟ್ಟು ಲಾಭ",
        "saved": "ಅವಧಿ ರಕ್ಷಣಾ ಮೌಲ್ಯ",
        "low": "ಕಡಿಮೆ ಸ್ಟಾಕ್",
    },
    "hi": {
        "title": "स्मार्टशॉप इन्वेंटरी और सेल्स मैनेजर",
        "subtitle": "आसान बिलिंग, लाइव स्टॉक, एक्सपायरी अलर्ट और प्रॉफिट एनालिटिक्स",
        "demo_cta": "1-क्लिक डेमो शॉप खोलें",
        "owner_login": "वर्कस्पेस लॉगिन",
        "user_id": "शॉप / यूज़र ID",
        "password": "पासवर्ड / PIN",
        "backup_json": "शॉप JSON बैकअप",
        "restore_json": "बैकअप रीस्टोर करें (.json)",
        "logout": "लॉगआउट",
        "tab_counter": "काउंटर सारांश",
        "tab_billing": "POS बिलिंग",
        "tab_shelves": "स्टॉकरूम",
        "tab_promo": "प्रोमो स्टूडियो",
        "rev": "कुल बिक्री",
        "prof": "कुल मुनाफा",
        "saved": "एक्सपायरी सुरक्षा मूल्य",
        "low": "कम स्टॉक अलर्ट",
    },
}


def get_text(lang: str, key: str) -> str:
    pack = _TEXT.get(lang) or _TEXT["en"]
    return pack.get(key) or _TEXT["en"].get(key, key)
