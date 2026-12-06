"""Market catalogue: country, language, device and search engine for a project.

Google Ads / DataForSEO country targets use criterion id = 2000 + ISO 3166-1 numeric code
(United States 840 -> 2840, India 356 -> 2356). The catalogue keeps the ISO numeric code so the
location code is derived, never typed by hand.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

# ISO alpha-2 -> (name, ISO numeric, default language)
COUNTRIES: Dict[str, Tuple[str, int, str]] = {
    "US": ("United States", 840, "en"), "GB": ("United Kingdom", 826, "en"), "IN": ("India", 356, "en"),
    "CA": ("Canada", 124, "en"), "AU": ("Australia", 36, "en"), "NZ": ("New Zealand", 554, "en"),
    "IE": ("Ireland", 372, "en"), "SG": ("Singapore", 702, "en"), "ZA": ("South Africa", 710, "en"),
    "AE": ("United Arab Emirates", 784, "en"), "SA": ("Saudi Arabia", 682, "ar"), "QA": ("Qatar", 634, "ar"),
    "DE": ("Germany", 276, "de"), "AT": ("Austria", 40, "de"), "CH": ("Switzerland", 756, "de"),
    "FR": ("France", 250, "fr"), "BE": ("Belgium", 56, "nl"), "NL": ("Netherlands", 528, "nl"),
    "ES": ("Spain", 724, "es"), "PT": ("Portugal", 620, "pt"), "IT": ("Italy", 380, "it"),
    "SE": ("Sweden", 752, "sv"), "NO": ("Norway", 578, "no"), "DK": ("Denmark", 208, "da"),
    "FI": ("Finland", 246, "fi"), "PL": ("Poland", 616, "pl"), "CZ": ("Czechia", 203, "cs"),
    "RO": ("Romania", 642, "ro"), "HU": ("Hungary", 348, "hu"), "GR": ("Greece", 300, "el"),
    "TR": ("Turkey", 792, "tr"), "IL": ("Israel", 376, "he"), "EG": ("Egypt", 818, "ar"),
    "NG": ("Nigeria", 566, "en"), "KE": ("Kenya", 404, "en"), "BR": ("Brazil", 76, "pt"),
    "MX": ("Mexico", 484, "es"), "AR": ("Argentina", 32, "es"), "CL": ("Chile", 152, "es"),
    "CO": ("Colombia", 170, "es"), "PE": ("Peru", 604, "es"), "JP": ("Japan", 392, "ja"),
    "KR": ("South Korea", 410, "ko"), "CN": ("China", 156, "zh"), "HK": ("Hong Kong", 344, "zh"),
    "TW": ("Taiwan", 158, "zh"), "ID": ("Indonesia", 360, "id"), "MY": ("Malaysia", 458, "en"),
    "PH": ("Philippines", 608, "en"), "TH": ("Thailand", 764, "th"), "VN": ("Vietnam", 704, "vi"),
    "PK": ("Pakistan", 586, "en"), "BD": ("Bangladesh", 50, "en"), "LK": ("Sri Lanka", 144, "en"),
    "NP": ("Nepal", 524, "en"), "UA": ("Ukraine", 804, "uk"),
}

LANGUAGES: Dict[str, str] = {
    "en": "English", "hi": "Hindi", "ar": "Arabic", "de": "German", "fr": "French", "nl": "Dutch",
    "es": "Spanish", "pt": "Portuguese", "it": "Italian", "sv": "Swedish", "no": "Norwegian",
    "da": "Danish", "fi": "Finnish", "pl": "Polish", "cs": "Czech", "ro": "Romanian", "hu": "Hungarian",
    "el": "Greek", "tr": "Turkish", "he": "Hebrew", "ja": "Japanese", "ko": "Korean", "zh": "Chinese",
    "id": "Indonesian", "th": "Thai", "vi": "Vietnamese", "uk": "Ukrainian", "bn": "Bengali",
    "ta": "Tamil", "te": "Telugu", "mr": "Marathi", "ur": "Urdu", "ms": "Malay",
}

DEVICES = ("desktop", "mobile")
SEARCH_ENGINES = ("google", "bing")


class InvalidMarket(ValueError):
    pass


def validate_market(country: str, language: Optional[str], device: str, search_engine: str) -> Tuple[str, str, str, str]:
    cc = (country or "").strip().upper()
    if cc not in COUNTRIES:
        raise InvalidMarket(f"Unsupported country '{country}'.")
    lang = (language or COUNTRIES[cc][2]).strip().lower()
    if lang not in LANGUAGES:
        raise InvalidMarket(f"Unsupported language '{language}'.")
    dev = (device or "desktop").strip().lower()
    if dev not in DEVICES:
        raise InvalidMarket("Device must be desktop or mobile.")
    engine = (search_engine or "google").strip().lower()
    if engine not in SEARCH_ENGINES:
        raise InvalidMarket("Search engine must be google or bing.")
    return cc, lang, dev, engine


def location_code(country: str) -> int:
    """DataForSEO / Google Ads country location code."""
    return 2000 + COUNTRIES[country.upper()][1]


def catalogue() -> Dict[str, List[Dict[str, object]]]:
    return {
        "countries": [
            {"code": cc, "name": name, "default_language": lang, "location_code": 2000 + num}
            for cc, (name, num, lang) in sorted(COUNTRIES.items(), key=lambda kv: kv[1][0])
        ],
        "languages": [{"code": c, "name": n} for c, n in sorted(LANGUAGES.items(), key=lambda kv: kv[1])],
        "devices": list(DEVICES),
        "search_engines": list(SEARCH_ENGINES),
    }
