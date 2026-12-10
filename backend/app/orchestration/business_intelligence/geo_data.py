"""ISO 3166-1 country list, common aliases, regions and currency->country map (no external dependency)."""
from __future__ import annotations

import re
from typing import Dict, Optional, Set

_ISO = (
    "AD:Andorra|AE:United Arab Emirates|AF:Afghanistan|AG:Antigua and Barbuda|AL:Albania|AM:Armenia|AO:Angola|"
    "AR:Argentina|AT:Austria|AU:Australia|AZ:Azerbaijan|BA:Bosnia and Herzegovina|BB:Barbados|BD:Bangladesh|"
    "BE:Belgium|BF:Burkina Faso|BG:Bulgaria|BH:Bahrain|BI:Burundi|BJ:Benin|BN:Brunei|BO:Bolivia|BR:Brazil|"
    "BS:Bahamas|BT:Bhutan|BW:Botswana|BY:Belarus|BZ:Belize|CA:Canada|CD:Democratic Republic of the Congo|"
    "CF:Central African Republic|CG:Republic of the Congo|CH:Switzerland|CI:Cote d'Ivoire|CL:Chile|CM:Cameroon|"
    "CN:China|CO:Colombia|CR:Costa Rica|CU:Cuba|CV:Cape Verde|CY:Cyprus|CZ:Czech Republic|DE:Germany|DJ:Djibouti|"
    "DK:Denmark|DM:Dominica|DO:Dominican Republic|DZ:Algeria|EC:Ecuador|EE:Estonia|EG:Egypt|ER:Eritrea|ES:Spain|"
    "ET:Ethiopia|FI:Finland|FJ:Fiji|FM:Micronesia|FR:France|GA:Gabon|GB:United Kingdom|GD:Grenada|GE:Georgia|"
    "GH:Ghana|GM:Gambia|GN:Guinea|GQ:Equatorial Guinea|GR:Greece|GT:Guatemala|GW:Guinea-Bissau|GY:Guyana|"
    "HK:Hong Kong|HN:Honduras|HR:Croatia|HT:Haiti|HU:Hungary|ID:Indonesia|IE:Ireland|IL:Israel|IN:India|IQ:Iraq|"
    "IR:Iran|IS:Iceland|IT:Italy|JM:Jamaica|JO:Jordan|JP:Japan|KE:Kenya|KG:Kyrgyzstan|KH:Cambodia|KI:Kiribati|"
    "KM:Comoros|KN:Saint Kitts and Nevis|KP:North Korea|KR:South Korea|KW:Kuwait|KZ:Kazakhstan|LA:Laos|"
    "LB:Lebanon|LC:Saint Lucia|LI:Liechtenstein|LK:Sri Lanka|LR:Liberia|LS:Lesotho|LT:Lithuania|LU:Luxembourg|"
    "LV:Latvia|LY:Libya|MA:Morocco|MC:Monaco|MD:Moldova|ME:Montenegro|MG:Madagascar|MH:Marshall Islands|"
    "MK:North Macedonia|ML:Mali|MM:Myanmar|MN:Mongolia|MO:Macao|MR:Mauritania|MT:Malta|MU:Mauritius|MV:Maldives|"
    "MW:Malawi|MX:Mexico|MY:Malaysia|MZ:Mozambique|NA:Namibia|NE:Niger|NG:Nigeria|NI:Nicaragua|NL:Netherlands|"
    "NO:Norway|NP:Nepal|NR:Nauru|NZ:New Zealand|OM:Oman|PA:Panama|PE:Peru|PG:Papua New Guinea|PH:Philippines|"
    "PK:Pakistan|PL:Poland|PR:Puerto Rico|PS:Palestine|PT:Portugal|PW:Palau|PY:Paraguay|QA:Qatar|RO:Romania|"
    "RS:Serbia|RU:Russia|RW:Rwanda|SA:Saudi Arabia|SB:Solomon Islands|SC:Seychelles|SD:Sudan|SE:Sweden|"
    "SG:Singapore|SI:Slovenia|SK:Slovakia|SL:Sierra Leone|SM:San Marino|SN:Senegal|SO:Somalia|SR:Suriname|"
    "SS:South Sudan|ST:Sao Tome and Principe|SV:El Salvador|SY:Syria|SZ:Eswatini|TD:Chad|TG:Togo|TH:Thailand|"
    "TJ:Tajikistan|TL:Timor-Leste|TM:Turkmenistan|TN:Tunisia|TO:Tonga|TR:Turkey|TT:Trinidad and Tobago|TV:Tuvalu|"
    "TW:Taiwan|TZ:Tanzania|UA:Ukraine|UG:Uganda|US:United States|UY:Uruguay|UZ:Uzbekistan|VA:Vatican City|"
    "VC:Saint Vincent and the Grenadines|VE:Venezuela|VN:Vietnam|VU:Vanuatu|WS:Samoa|XK:Kosovo|YE:Yemen|"
    "ZA:South Africa|ZM:Zambia|ZW:Zimbabwe"
)
COUNTRIES: Dict[str, str] = dict(item.split(":", 1) for item in _ISO.split("|"))
_ALIASES = {
    "usa": "US", "u.s.": "US", "u.s.a.": "US", "united states of america": "US", "america": "US",
    "uk": "GB", "u.k.": "GB", "great britain": "GB", "britain": "GB", "england": "GB", "scotland": "GB",
    "wales": "GB", "northern ireland": "GB", "uae": "AE", "emirates": "AE", "czechia": "CZ", "holland": "NL",
    "the netherlands": "NL", "korea": "KR", "republic of korea": "KR", "russian federation": "RU",
    "ivory coast": "CI", "turkiye": "TR", "türkiye": "TR", "viet nam": "VN", "burma": "MM", "swaziland": "SZ",
    "macedonia": "MK", "deutschland": "DE", "españa": "ES", "brasil": "BR", "méxico": "MX", "bharat": "IN",
}
# Regions are valid market statements but not countries.
REGIONS = {"global", "worldwide", "international", "europe", "eu", "emea", "apac", "asia", "asia pacific",
           "north america", "south america", "latin america", "latam", "middle east", "africa", "oceania",
           "nordics", "dach", "benelux", "gcc", "mena", "anz", "southeast asia", "sea", "caribbean"}

_NAME_TO_CODE = {name.lower(): code for code, name in COUNTRIES.items()}
_NAME_TO_CODE.update(_ALIASES)

_EUROZONE = {"AT", "BE", "HR", "CY", "EE", "FI", "FR", "DE", "GR", "IE", "IT", "LV", "LT", "LU", "MT", "NL",
             "PT", "SK", "SI", "ES", "MC", "SM", "VA", "AD", "ME", "XK"}
# USD is used internationally, so it is not treated as evidence of a US market.
CURRENCY_COUNTRIES: Dict[str, Set[str]] = {
    "EUR": _EUROZONE, "GBP": {"GB"}, "INR": {"IN"}, "AUD": {"AU"}, "CAD": {"CA"}, "JPY": {"JP"},
    "CHF": {"CH", "LI"}, "SGD": {"SG"}, "AED": {"AE"}, "BRL": {"BR"}, "ZAR": {"ZA"}, "NZD": {"NZ"},
    "SEK": {"SE"}, "NOK": {"NO"}, "DKK": {"DK"}, "MXN": {"MX"}, "CNY": {"CN"}, "HKD": {"HK"}, "KRW": {"KR"},
    "PLN": {"PL"}, "TRY": {"TR"}, "IDR": {"ID"}, "MYR": {"MY"}, "PHP": {"PH"}, "THB": {"TH"}, "SAR": {"SA"},
    "NGN": {"NG"}, "KES": {"KE"}, "EGP": {"EG"}, "PKR": {"PK"}, "BDT": {"BD"}, "ILS": {"IL"},
}
SYMBOL_CURRENCY = {"€": "EUR", "£": "GBP", "₹": "INR", "¥": "JPY", "A$": "AUD", "C$": "CAD", "R$": "BRL",
                   "RS": "INR", "RS.": "INR", "US$": "USD", "$": "USD"}


def country_code(value: str) -> Optional[str]:
    """ISO alpha-2 code for a country name/alias/code, None if it is not a country."""
    v = re.sub(r"\s+", " ", str(value or "").strip()).strip(".,;")
    if not v:
        return None
    if len(v) == 2 and v.upper() in COUNTRIES:
        return v.upper()
    return _NAME_TO_CODE.get(v.lower())


def is_region(value: str) -> bool:
    return str(value or "").strip().lower() in REGIONS


def currency_code(value: str) -> Optional[str]:
    v = str(value or "").strip().upper()
    if not v:
        return None
    if v in CURRENCY_COUNTRIES or v == "USD":
        return v
    return SYMBOL_CURRENCY.get(v) or SYMBOL_CURRENCY.get(str(value).strip())
