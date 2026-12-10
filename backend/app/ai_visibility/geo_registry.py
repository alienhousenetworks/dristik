"""Geographic location registry for AI visibility monitoring.

Countries come from the market catalogue (``app.workspace.markets``). Regions (states, provinces)
and cities are a curated list with coordinates (for the map), aliases (for checking whether an
answer is about the place) and the provider spelling used for location targeting
(``provider_name``: "City,Region,Country", the format DataForSEO accepts as ``location_name``).

Places not in the registry can still be monitored; they are marked ``registered: False`` and are
targeted at country level only (the city is then only stated in the prompt, if at all).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from app.workspace.markets import COUNTRIES, LANGUAGES

# ISO alpha-2 -> (lat, lon) approximate centroid, for the map.
COUNTRY_CENTROIDS: Dict[str, Tuple[float, float]] = {
    "US": (39.8, -98.6), "GB": (54.0, -2.5), "IN": (22.0, 79.0), "CA": (56.1, -106.3), "AU": (-25.3, 133.8),
    "NZ": (-41.3, 174.0), "IE": (53.4, -8.2), "SG": (1.35, 103.8), "ZA": (-30.6, 22.9), "AE": (23.4, 53.8),
    "SA": (23.9, 45.1), "QA": (25.3, 51.2), "DE": (51.2, 10.4), "AT": (47.5, 14.6), "CH": (46.8, 8.2),
    "FR": (46.2, 2.2), "BE": (50.5, 4.5), "NL": (52.1, 5.3), "ES": (40.5, -3.7), "PT": (39.4, -8.2),
    "IT": (41.9, 12.6), "SE": (60.1, 18.6), "NO": (60.5, 8.5), "DK": (56.3, 9.5), "FI": (61.9, 25.7),
    "PL": (51.9, 19.1), "CZ": (49.8, 15.5), "RO": (45.9, 25.0), "HU": (47.2, 19.5), "GR": (39.1, 21.8),
    "TR": (39.0, 35.2), "IL": (31.0, 34.9), "EG": (26.8, 30.8), "NG": (9.1, 8.7), "KE": (-0.02, 37.9),
    "BR": (-14.2, -51.9), "MX": (23.6, -102.6), "AR": (-38.4, -63.6), "CL": (-35.7, -71.5), "CO": (4.6, -74.3),
    "PE": (-9.2, -75.0), "JP": (36.2, 138.3), "KR": (35.9, 127.8), "CN": (35.9, 104.2), "HK": (22.3, 114.2),
    "TW": (23.7, 121.0), "ID": (-0.8, 113.9), "MY": (4.2, 102.0), "PH": (12.9, 121.8), "TH": (15.9, 100.99),
    "VN": (14.1, 108.3), "PK": (30.4, 69.3), "BD": (23.7, 90.4), "LK": (7.9, 80.8), "NP": (28.4, 84.1),
    "UA": (48.4, 31.2),
}

# Country-code top-level domains (".co.uk" etc. are matched by suffix).
CCTLD: Dict[str, Tuple[str, ...]] = {
    "US": (".us",), "GB": (".uk",), "IN": (".in",), "CA": (".ca",), "AU": (".au",), "NZ": (".nz",), "IE": (".ie",),
    "SG": (".sg",), "ZA": (".za",), "AE": (".ae",), "SA": (".sa",), "QA": (".qa",), "DE": (".de",), "AT": (".at",),
    "CH": (".ch",), "FR": (".fr",), "BE": (".be",), "NL": (".nl",), "ES": (".es",), "PT": (".pt",), "IT": (".it",),
    "SE": (".se",), "NO": (".no",), "DK": (".dk",), "FI": (".fi",), "PL": (".pl",), "CZ": (".cz",), "RO": (".ro",),
    "HU": (".hu",), "GR": (".gr",), "TR": (".tr",), "IL": (".il",), "EG": (".eg",), "NG": (".ng",), "KE": (".ke",),
    "BR": (".br",), "MX": (".mx",), "AR": (".ar",), "CL": (".cl",), "CO": (".co",), "PE": (".pe",), "JP": (".jp",),
    "KR": (".kr",), "CN": (".cn",), "HK": (".hk",), "TW": (".tw",), "ID": (".id",), "MY": (".my",), "PH": (".ph",),
    "TH": (".th",), "VN": (".vn",), "PK": (".pk",), "BD": (".bd",), "LK": (".lk",), "NP": (".np",), "UA": (".ua",),
}

# Country -> regions (states / provinces / nations). Only markets where regional targeting is common.
REGIONS: Dict[str, Tuple[str, ...]] = {
    "IN": ("Andhra Pradesh", "Assam", "Bihar", "Chhattisgarh", "Delhi", "Goa", "Gujarat", "Haryana", "Jharkhand",
           "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Odisha", "Punjab", "Rajasthan", "Tamil Nadu",
           "Telangana", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Chandigarh", "Jammu and Kashmir"),
    "US": ("Alabama", "Arizona", "California", "Colorado", "Florida", "Georgia", "Illinois", "Massachusetts",
           "Michigan", "Minnesota", "Nevada", "New Jersey", "New York", "North Carolina", "Ohio", "Oregon",
           "Pennsylvania", "Tennessee", "Texas", "Utah", "Virginia", "Washington", "District of Columbia"),
    "GB": ("England", "Scotland", "Wales", "Northern Ireland"),
    "CA": ("Alberta", "British Columbia", "Manitoba", "Nova Scotia", "Ontario", "Quebec", "Saskatchewan"),
    "AU": ("New South Wales", "Queensland", "South Australia", "Victoria", "Western Australia",
           "Australian Capital Territory", "Tasmania"),
    "DE": ("Bavaria", "Berlin", "Hamburg", "Hesse", "Lower Saxony", "North Rhine-Westphalia", "Baden-Wurttemberg",
           "Saxony"),
    "AE": ("Abu Dhabi", "Dubai", "Sharjah"),
}

# (city, region, country, lat, lon, aliases)
_CITIES: Tuple[Tuple[str, str, str, float, float, Tuple[str, ...]], ...] = (
    ("Kolkata", "West Bengal", "IN", 22.57, 88.36, ("Calcutta",)),
    ("Mumbai", "Maharashtra", "IN", 19.08, 72.88, ("Bombay",)),
    ("Delhi", "Delhi", "IN", 28.61, 77.21, ("New Delhi",)),
    ("Bengaluru", "Karnataka", "IN", 12.97, 77.59, ("Bangalore",)),
    ("Hyderabad", "Telangana", "IN", 17.39, 78.49, ()),
    ("Chennai", "Tamil Nadu", "IN", 13.08, 80.27, ("Madras",)),
    ("Pune", "Maharashtra", "IN", 18.52, 73.86, ()),
    ("Ahmedabad", "Gujarat", "IN", 23.02, 72.57, ()),
    ("Jaipur", "Rajasthan", "IN", 26.91, 75.79, ()),
    ("Lucknow", "Uttar Pradesh", "IN", 26.85, 80.95, ()),
    ("Chandigarh", "Chandigarh", "IN", 30.73, 76.78, ()),
    ("Kochi", "Kerala", "IN", 9.93, 76.27, ("Cochin",)),
    ("Bhubaneswar", "Odisha", "IN", 20.30, 85.82, ()),
    ("Guwahati", "Assam", "IN", 26.14, 91.74, ()),
    ("Indore", "Madhya Pradesh", "IN", 22.72, 75.86, ()),
    ("Noida", "Uttar Pradesh", "IN", 28.54, 77.39, ()),
    ("Gurugram", "Haryana", "IN", 28.46, 77.03, ("Gurgaon",)),
    ("Patna", "Bihar", "IN", 25.59, 85.14, ()),
    ("Surat", "Gujarat", "IN", 21.17, 72.83, ()),
    ("Coimbatore", "Tamil Nadu", "IN", 11.02, 76.96, ()),
    ("New York", "New York", "US", 40.71, -74.01, ("NYC", "New York City")),
    ("Los Angeles", "California", "US", 34.05, -118.24, ("LA",)),
    ("San Francisco", "California", "US", 37.77, -122.42, ("SF",)),
    ("San Diego", "California", "US", 32.72, -117.16, ()),
    ("Chicago", "Illinois", "US", 41.88, -87.63, ()),
    ("Houston", "Texas", "US", 29.76, -95.37, ()),
    ("Austin", "Texas", "US", 30.27, -97.74, ()),
    ("Dallas", "Texas", "US", 32.78, -96.80, ()),
    ("Miami", "Florida", "US", 25.76, -80.19, ()),
    ("Atlanta", "Georgia", "US", 33.75, -84.39, ()),
    ("Boston", "Massachusetts", "US", 42.36, -71.06, ()),
    ("Seattle", "Washington", "US", 47.61, -122.33, ()),
    ("Denver", "Colorado", "US", 39.74, -104.99, ()),
    ("Phoenix", "Arizona", "US", 33.45, -112.07, ()),
    ("Philadelphia", "Pennsylvania", "US", 39.95, -75.17, ()),
    ("Washington", "District of Columbia", "US", 38.91, -77.04, ("Washington DC", "Washington, D.C.")),
    ("Las Vegas", "Nevada", "US", 36.17, -115.14, ()),
    ("Nashville", "Tennessee", "US", 36.16, -86.78, ()),
    ("Portland", "Oregon", "US", 45.52, -122.68, ()),
    ("Minneapolis", "Minnesota", "US", 44.98, -93.27, ()),
    ("London", "England", "GB", 51.51, -0.13, ()),
    ("Manchester", "England", "GB", 53.48, -2.24, ()),
    ("Birmingham", "England", "GB", 52.49, -1.89, ()),
    ("Leeds", "England", "GB", 53.80, -1.55, ()),
    ("Bristol", "England", "GB", 51.45, -2.59, ()),
    ("Liverpool", "England", "GB", 53.41, -2.99, ()),
    ("Edinburgh", "Scotland", "GB", 55.95, -3.19, ()),
    ("Glasgow", "Scotland", "GB", 55.86, -4.25, ()),
    ("Cardiff", "Wales", "GB", 51.48, -3.18, ()),
    ("Belfast", "Northern Ireland", "GB", 54.60, -5.93, ()),
    ("Toronto", "Ontario", "CA", 43.65, -79.38, ()),
    ("Vancouver", "British Columbia", "CA", 49.28, -123.12, ()),
    ("Montreal", "Quebec", "CA", 45.50, -73.57, ("Montréal",)),
    ("Calgary", "Alberta", "CA", 51.05, -114.07, ()),
    ("Ottawa", "Ontario", "CA", 45.42, -75.70, ()),
    ("Sydney", "New South Wales", "AU", -33.87, 151.21, ()),
    ("Melbourne", "Victoria", "AU", -37.81, 144.96, ()),
    ("Brisbane", "Queensland", "AU", -27.47, 153.03, ()),
    ("Perth", "Western Australia", "AU", -31.95, 115.86, ()),
    ("Adelaide", "South Australia", "AU", -34.93, 138.60, ()),
    ("Berlin", "Berlin", "DE", 52.52, 13.40, ()),
    ("Munich", "Bavaria", "DE", 48.14, 11.58, ("München",)),
    ("Hamburg", "Hamburg", "DE", 53.55, 9.99, ()),
    ("Frankfurt", "Hesse", "DE", 50.11, 8.68, ("Frankfurt am Main",)),
    ("Cologne", "North Rhine-Westphalia", "DE", 50.94, 6.96, ("Köln",)),
    ("Dubai", "Dubai", "AE", 25.20, 55.27, ()),
    ("Abu Dhabi", "Abu Dhabi", "AE", 24.45, 54.38, ()),
    ("Sharjah", "Sharjah", "AE", 25.35, 55.42, ()),
    ("Singapore", "", "SG", 1.35, 103.82, ()),
    ("Paris", "", "FR", 48.86, 2.35, ()),
    ("Lyon", "", "FR", 45.76, 4.84, ()),
    ("Madrid", "", "ES", 40.42, -3.70, ()),
    ("Barcelona", "", "ES", 41.39, 2.17, ()),
    ("Amsterdam", "", "NL", 52.37, 4.90, ()),
    ("Dublin", "", "IE", 53.35, -6.26, ()),
    ("Milan", "", "IT", 45.46, 9.19, ("Milano",)),
    ("Rome", "", "IT", 41.90, 12.50, ("Roma",)),
    ("Stockholm", "", "SE", 59.33, 18.07, ()),
    ("Zurich", "", "CH", 47.38, 8.54, ("Zürich",)),
    ("Riyadh", "", "SA", 24.71, 46.68, ()),
    ("Doha", "", "QA", 25.29, 51.53, ()),
    ("Johannesburg", "", "ZA", -26.20, 28.05, ()),
    ("Cape Town", "", "ZA", -33.92, 18.42, ()),
    ("Lagos", "", "NG", 6.52, 3.38, ()),
    ("Nairobi", "", "KE", -1.29, 36.82, ()),
    ("São Paulo", "", "BR", -23.55, -46.63, ("Sao Paulo",)),
    ("Mexico City", "", "MX", 19.43, -99.13, ("Ciudad de México",)),
    ("Tokyo", "", "JP", 35.68, 139.69, ()),
    ("Seoul", "", "KR", 37.57, 126.98, ()),
    ("Hong Kong", "", "HK", 22.32, 114.17, ()),
    ("Jakarta", "", "ID", -6.21, 106.85, ()),
    ("Kuala Lumpur", "", "MY", 3.14, 101.69, ("KL",)),
    ("Manila", "", "PH", 14.60, 120.98, ()),
    ("Bangkok", "", "TH", 13.76, 100.50, ()),
    ("Karachi", "", "PK", 24.86, 67.01, ()),
    ("Lahore", "", "PK", 31.55, 74.34, ()),
    ("Dhaka", "", "BD", 23.81, 90.41, ()),
    ("Colombo", "", "LK", 6.93, 79.86, ()),
    ("Kathmandu", "", "NP", 27.72, 85.32, ()),
    ("Auckland", "", "NZ", -36.85, 174.76, ()),
    ("Tel Aviv", "", "IL", 32.09, 34.78, ()),
    ("Istanbul", "", "TR", 41.01, 28.98, ()),
    ("Cairo", "", "EG", 30.04, 31.24, ()),
)

PHONE_PREFIX: Dict[str, str] = {
    "IN": "+91", "US": "+1", "CA": "+1", "GB": "+44", "AU": "+61", "DE": "+49", "AE": "+971", "SG": "+65",
    "FR": "+33", "ES": "+34", "NL": "+31", "IE": "+353", "IT": "+39", "SA": "+966", "ZA": "+27", "NZ": "+64",
}
CURRENCY: Dict[str, Tuple[str, ...]] = {
    "IN": ("₹", "INR", "rupee", "lakh", "crore"), "US": ("USD",), "GB": ("£", "GBP"), "AU": ("AUD", "A$"),
    "CA": ("CAD", "C$"), "AE": ("AED", "dirham"), "SG": ("SGD", "S$"), "DE": ("€", "EUR"), "FR": ("€", "EUR"),
    "ES": ("€", "EUR"), "IT": ("€", "EUR"), "NL": ("€", "EUR"), "IE": ("€", "EUR"), "JP": ("¥", "JPY", "yen"),
}


def slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


def _city_dict(c: Tuple[str, str, str, float, float, Tuple[str, ...]]) -> Dict[str, Any]:
    name, region, cc, lat, lon, aliases = c
    country = COUNTRIES[cc][0]
    return {"level": "city", "id": f"{cc}:{slug(region) or '-'}:{slug(name)}", "name": name, "region": region,
            "country": cc, "country_name": country, "lat": lat, "lon": lon, "aliases": list(aliases),
            "provider_name": ",".join(p for p in (name, region, country) if p), "registered": True}


CITIES: List[Dict[str, Any]] = [_city_dict(c) for c in _CITIES if c[2] in COUNTRIES]
_CITY_INDEX: Dict[Tuple[str, str], Dict[str, Any]] = {}
for _c in CITIES:
    for _n in [_c["name"], *_c["aliases"]]:
        _CITY_INDEX[(_c["country"], slug(_n))] = _c


def find_city(country: str, name: str) -> Optional[Dict[str, Any]]:
    return _CITY_INDEX.get(((country or "").upper(), slug(name)))


def find_region(country: str, name: str) -> Optional[str]:
    s = slug(name)
    return next((r for r in REGIONS.get((country or "").upper(), ()) if slug(r) == s), None)


def region_centroid(country: str, region: str) -> Optional[Tuple[float, float]]:
    pts = [(c["lat"], c["lon"]) for c in CITIES if c["country"] == country and c["region"] == region]
    if not pts:
        return None
    return round(sum(p[0] for p in pts) / len(pts), 2), round(sum(p[1] for p in pts) / len(pts), 2)


def resolve(loc: Dict[str, Any]) -> Dict[str, Any]:
    """Describe a monitored location: its level, registry entry, coordinates and provider spelling."""
    cc = (loc.get("country") or "").upper()
    country_name = COUNTRIES.get(cc, (cc, 0, "en"))[0]
    city, region = (loc.get("city") or "").strip(), (loc.get("region") or "").strip()
    out: Dict[str, Any] = {"country": cc, "country_name": country_name, "region": region or None, "city": city or None,
                           "language": loc.get("language") or "en", "registered": True, "aliases": []}
    if city:
        hit = find_city(cc, city)
        if hit:
            out.update(level="city", city=hit["name"], region=region or hit["region"] or None, lat=hit["lat"],
                       lon=hit["lon"], aliases=[hit["name"], *hit["aliases"]], provider_name=hit["provider_name"])
        else:
            c = COUNTRY_CENTROIDS.get(cc)
            out.update(level="city", registered=False, aliases=[city], provider_name=None,
                       lat=c[0] if c else None, lon=c[1] if c else None)
        return out
    if region:
        known = find_region(cc, region)
        c = region_centroid(cc, known or region) or COUNTRY_CENTROIDS.get(cc)
        out.update(level="region", region=known or region, registered=bool(known), aliases=[known or region],
                   provider_name=f"{known},{country_name}" if known else None,
                   lat=c[0] if c else None, lon=c[1] if c else None)
        return out
    c = COUNTRY_CENTROIDS.get(cc)
    out.update(level="country", aliases=[country_name], provider_name=country_name,
               lat=c[0] if c else None, lon=c[1] if c else None)
    return out


def search(query: str = "", country: str = "", limit: int = 50) -> Dict[str, Any]:
    q = slug(query)
    cc = (country or "").upper()
    cities = [c for c in CITIES if (not cc or c["country"] == cc)
              and (not q or q in slug(c["name"]) or any(q in slug(a) for a in c["aliases"]) or q in slug(c["region"]))]
    regions = [{"level": "region", "name": r, "country": k, "country_name": COUNTRIES[k][0]}
               for k, rs in REGIONS.items() if (not cc or k == cc) for r in rs if not q or q in slug(r)]
    countries = [{"level": "country", "code": k, "name": v[0], "default_language": v[2]}
                 for k, v in sorted(COUNTRIES.items(), key=lambda kv: kv[1][0])
                 if (not cc or k == cc) and (not q or q in slug(v[0]) or q == k.lower())]
    return {"countries": countries[:limit], "regions": regions[:limit], "cities": cities[:limit],
            "languages": [{"code": c, "name": n} for c, n in sorted(LANGUAGES.items(), key=lambda kv: kv[1])]}


def all_place_terms() -> List[Tuple[str, Dict[str, Any]]]:
    """(term, city) for every registered city name and alias, longest first."""
    terms = [(t, c) for c in CITIES for t in [c["name"], *c["aliases"]] if len(t) >= 3]
    return sorted(terms, key=lambda x: -len(x[0]))
