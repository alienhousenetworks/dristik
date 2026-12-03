"""Cross-surface entity resolution (remediation plan §4.2).

Builds one entity inventory (brand, parent, subsidiaries, products, services,
people, locations, categories, audiences, partners, certifications, awards,
research, external references) and compares the identity facts across:

    website · structured data · about page · social profiles · business directories
    · external publications

Detected: different brand descriptions, conflicting organisation names, inconsistent
service categories, duplicate entities, ambiguous identity, contradictory founding
dates and locations. Unsupported claims are scored by claim verifiability, not here.

The consistency score answers one question: do the surfaces that state a fact agree?
It is NOT an authority score. A small, unknown brand can be perfectly consistent.
Surfaces with no data are reported NOT_CONNECTED / NOT_FOUND and compare nothing.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from app.domain.models import PageEvidence
from app.geo.entity_graph import (
    _ADDRESS_RE,
    _EMAIL_RE,
    _PHONE_RE,
    _as_text,
    _brand_token,
    _contact_value,
    _flatten,
    _host,
    _is_home,
    _is_placeholder,
    _names_agree,
    _norm_name,
    _types_of,
)

SURFACES = ("website", "structured_data", "about_page", "social_profiles", "directories", "external_publications")

_ORG_TYPES = {"Organization", "LocalBusiness", "Corporation", "ProfessionalService", "OnlineBusiness", "NGO"}
_SOCIAL_HOSTS = {
    "linkedin.com": "LinkedIn", "x.com": "X", "twitter.com": "X", "facebook.com": "Facebook",
    "instagram.com": "Instagram", "youtube.com": "YouTube", "github.com": "GitHub", "tiktok.com": "TikTok",
    "pinterest.com": "Pinterest", "threads.net": "Threads", "medium.com": "Medium", "crunchbase.com": "Crunchbase",
    "wikipedia.org": "Wikipedia", "wikidata.org": "Wikidata", "clutch.co": "Clutch", "g2.com": "G2",
}
_ABOUT_PATHS = ("/about", "/company", "/who-we-are", "/our-story", "/team")
_FOUNDED_RE = re.compile(r"\b(?:founded|established|incorporated|since)\s+(?:in\s+)?((?:19|20)\d{2})\b", re.I)
_CERT_RE = re.compile(r"\b(?:ISO\s?\d{4,5}(?::\d{4})?|SOC\s?[12](?:\s+Type\s+I{1,2})?|PCI[- ]DSS|HIPAA|GDPR|CMMI(?:\s+Level\s+\d)?|B\s?Corp)\b")
_AWARD_RE = re.compile(r"([A-Z][^.\n]{3,80}\b(?:Award|Awards|Winner|Finalist)\b[^.\n]{0,40})")
_STOP = frozenset({"the", "and", "for", "with", "our", "your", "you", "are", "that", "this", "from", "into", "have", "has", "we"})


class EntityMention(BaseModel):
    value: str
    surface: str
    url: Optional[str] = None


class SurfaceFact(BaseModel):
    surface: str
    field: str
    value: str
    url: Optional[str] = None


class SurfaceConflict(BaseModel):
    kind: str  # name | description | category | location | founding_date | phone | email | website | duplicate_entity | social_links
    severity: str = "MEDIUM"
    left: SurfaceFact
    right: SurfaceFact
    explanation: str


class SurfaceStatus(BaseModel):
    surface: str
    status: str  # OBSERVED | NOT_FOUND | NOT_CONNECTED
    facts: int = 0
    note: str = ""


class EntitySurfaceReport(BaseModel):
    method: str = (
        "Identity facts (name, description, category, phone, email, location, founding year, website) are "
        "read from each surface and compared pairwise. Consistency = agreeing pairs / compared pairs x 100."
    )
    disclaimer: str = (
        "Entity consistency is not external authority. A consistent entity can still be unknown or "
        "unrecognised; authority is measured separately and only from a connected source."
    )
    consistency_score: Optional[float] = None
    compared_pairs: int = 0
    agreeing_pairs: int = 0
    surfaces: List[SurfaceStatus] = Field(default_factory=list)
    facts: List[SurfaceFact] = Field(default_factory=list)
    conflicts: List[SurfaceConflict] = Field(default_factory=list)
    entities: Dict[str, List[EntityMention]] = Field(default_factory=dict)
    ambiguity: List[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Normalisers
# --------------------------------------------------------------------------- #

def _digits(value: str) -> str:
    d = re.sub(r"\D", "", value or "")
    return d[-10:] if len(d) >= 10 else d


def _tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower()) if w not in _STOP}


def _locality(value: str) -> str:
    """Comparable locality: the last two comma-separated parts, lower-cased."""
    parts = [p.strip().lower() for p in re.split(r",|\n", value or "") if p.strip()]
    parts = [re.sub(r"\b\d{3,}\b", "", p).strip() for p in parts]
    parts = [p for p in parts if p]
    return ", ".join(parts[-2:]) if parts else ""


def _agree(field: str, a: str, b: str) -> Optional[bool]:
    if not a or not b:
        return None
    if field == "name":
        return _names_agree(a, b)
    if field == "phone":
        return _digits(a) == _digits(b) if _digits(a) and _digits(b) else None
    if field == "email":
        return a.strip().lower() == b.strip().lower()
    if field == "website":
        return _host(a) == _host(b)
    if field == "founding_year":
        return a.strip() == b.strip()
    if field == "location":
        la, lb = _locality(a), _locality(b)
        if not la or not lb:
            return None
        ta, tb = set(la.replace(",", " ").split()), set(lb.replace(",", " ").split())
        return bool(ta & tb)
    if field in ("description", "category"):
        ta, tb = _tokens(a), _tokens(b)
        if len(ta) < 2 or len(tb) < 2:
            return None
        return len(ta & tb) / min(len(ta), len(tb)) >= 0.25
    return a.strip().lower() == b.strip().lower()


# --------------------------------------------------------------------------- #
# Surface readers
# --------------------------------------------------------------------------- #

def _schema_orgs(pages: Sequence[PageEvidence]) -> List[Tuple[str, Dict[str, Any]]]:
    return [(u, e) for u, e in _flatten(pages) if set(_types_of(e)) & _ORG_TYPES]


def _schema_facts(orgs: List[Tuple[str, Dict[str, Any]]]) -> List[SurfaceFact]:
    facts: List[SurfaceFact] = []
    if not orgs:
        return facts
    url, org = orgs[0]
    def add(field: str, value: str) -> None:
        if value and not _is_placeholder(value):
            facts.append(SurfaceFact(surface="structured_data", field=field, value=value, url=url))
    add("name", _as_text(org.get("legalName")) or _as_text(org.get("name")))
    add("description", _as_text(org.get("description")))
    add("phone", _contact_value(org, "telephone"))
    add("email", _contact_value(org, "email").replace("mailto:", ""))
    add("website", _as_text(org.get("url")))
    add("founding_year", (re.findall(r"(?:19|20)\d{2}", _as_text(org.get("foundingDate"))) or [""])[0])
    address = org.get("address")
    if isinstance(address, dict):
        add("location", ", ".join(_as_text(address.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry") if address.get(k)))
    else:
        add("location", _as_text(address))
    add("category", _as_text(org.get("knowsAbout")) or _as_text(org.get("industry")))
    return facts


def _text_facts(page: PageEvidence, surface: str, include_name: bool) -> List[SurfaceFact]:
    facts: List[SurfaceFact] = []
    body = page.body_text or ""
    url = page.url or None
    def add(field: str, value: str) -> None:
        if value:
            facts.append(SurfaceFact(surface=surface, field=field, value=value.strip(), url=url))
    if include_name:
        og = (page.og_tags or {}).get("og:site_name") or ""
        token = og or _brand_token(page.title or "")
        if token and len(token) <= 60 and token.lower() not in {"home", "welcome", "homepage"}:
            add("name", token)
    add("description", page.meta_description or "")
    m = _PHONE_RE.search(body)
    add("phone", m.group(0) if m else "")
    m = _EMAIL_RE.search(body)
    add("email", m.group(0) if m else "")
    m = _ADDRESS_RE.search(body)
    if m:
        tail = body[m.start(): m.start() + 120].split("\n")[0]
        add("location", tail)
    m = _FOUNDED_RE.search(body)
    add("founding_year", m.group(1) if m else "")
    return facts


def _social_links(pages: Sequence[PageEvidence]) -> Dict[str, str]:
    found: Dict[str, str] = {}
    for page in pages:
        for link in page.external_links or []:
            host = _host(link)
            for social, label in _SOCIAL_HOSTS.items():
                if host == social or host.endswith("." + social):
                    found.setdefault(label, link)
    return found


def _handle(url: str) -> str:
    path = [p for p in urlparse(url).path.split("/") if p and p not in {"company", "in", "user", "c", "channel", "pages", "@"}]
    return path[0].lstrip("@").lower() if path else ""


def _directory_facts(external_authority: Any) -> Tuple[List[SurfaceFact], str]:
    if not external_authority:
        return [], "NOT_CONNECTED"
    summary = (external_authority.get("citation_summary") if isinstance(external_authority, dict)
               else getattr(external_authority, "citation_summary", None)) or {}
    listings = summary.get("listing_details") or []
    facts: List[SurfaceFact] = []
    for listing in listings:
        source = listing.get("source") or "directory"
        url = listing.get("listing_url")
        for field, key in (("name", "name"), ("location", "address"), ("phone", "phone"),
                           ("website", "website"), ("category", "category")):
            value = str(listing.get(key) or "").strip()
            if value:
                facts.append(SurfaceFact(surface=f"directories:{source}", field=field, value=value, url=url))
    return facts, ("OBSERVED" if facts else "NOT_FOUND")


def _publication_facts(external_authority: Any) -> Tuple[List[SurfaceFact], str]:
    if not external_authority:
        return [], "NOT_CONNECTED"
    pubs = (external_authority.get("publications") if isinstance(external_authority, dict)
            else getattr(external_authority, "publications", None))
    if pubs is None:
        return [], "NOT_CONNECTED"
    facts = []
    for pub in pubs:
        for field in ("name", "description", "location", "founding_year"):
            value = str(pub.get(field) or "").strip()
            if value:
                facts.append(SurfaceFact(surface=f"external_publications:{pub.get('source') or 'publication'}",
                                         field=field, value=value, url=pub.get("url")))
    return facts, ("OBSERVED" if facts else "NOT_FOUND")


# --------------------------------------------------------------------------- #
# Entity inventory
# --------------------------------------------------------------------------- #

def _inventory(pages: Sequence[PageEvidence], brand: str) -> Dict[str, List[EntityMention]]:
    inv: Dict[str, List[EntityMention]] = {k: [] for k in (
        "brand", "parent_company", "subsidiaries", "products", "services", "people", "locations",
        "industry_categories", "customer_segments", "partnerships", "certifications", "awards",
        "published_research", "external_references",
    )}

    def add(kind: str, value: Any, url: str, surface: str = "structured_data") -> None:
        text = _as_text(value)
        if text and not _is_placeholder(text) and all(m.value.lower() != text.lower() for m in inv[kind]):
            inv[kind].append(EntityMention(value=text[:160], surface=surface, url=url or None))

    if brand:
        add("brand", brand, "", "profile")
    for url, ent in _flatten(pages):
        types = set(_types_of(ent))
        if types & _ORG_TYPES:
            add("brand", ent.get("name"), url)
            add("parent_company", ent.get("parentOrganization"), url)
            for sub in ent.get("subOrganization") or [] if isinstance(ent.get("subOrganization"), list) else [ent.get("subOrganization")]:
                add("subsidiaries", sub, url)
            for person in [ent.get("founder"), ent.get("employee")]:
                for p in person if isinstance(person, list) else [person]:
                    add("people", p, url)
            add("locations", ent.get("address"), url)
            add("locations", ent.get("areaServed"), url)
            add("industry_categories", ent.get("knowsAbout"), url)
            add("industry_categories", ent.get("industry"), url)
            add("customer_segments", ent.get("audience"), url)
            for member in ent.get("memberOf") or [] if isinstance(ent.get("memberOf"), list) else [ent.get("memberOf")]:
                add("partnerships", member, url)
            add("certifications", ent.get("hasCredential"), url)
            add("awards", ent.get("award"), url)
            for same in ent.get("sameAs") or [] if isinstance(ent.get("sameAs"), list) else [ent.get("sameAs")]:
                add("external_references", same, url)
        if types & {"Product", "SoftwareApplication"}:
            add("products", ent.get("name"), url)
        if "Service" in types:
            add("services", ent.get("name") or ent.get("serviceType"), url)
        if "Person" in types:
            add("people", ent.get("name"), url)
        if types & {"ScholarlyArticle", "Report", "Dataset", "TechArticle"}:
            add("published_research", ent.get("headline") or ent.get("name"), url)
    for page in pages:
        body = page.body_text or ""
        for m in _CERT_RE.finditer(body):
            add("certifications", m.group(0), page.url or "", "website")
        for m in _AWARD_RE.finditer(body):
            add("awards", m.group(1), page.url or "", "website")
    return inv


# --------------------------------------------------------------------------- #
# Comparison
# --------------------------------------------------------------------------- #

def _surface_family(surface: str) -> str:
    return surface.split(":", 1)[0]


def evaluate_entity_surfaces(
    pages: Sequence[PageEvidence],
    brand_name: str = "",
    external_authority: Any = None,
) -> EntitySurfaceReport:
    pages = list(pages or [])
    report = EntitySurfaceReport()
    orgs = _schema_orgs(pages)

    home = next((p for p in pages if _is_home(p)), pages[0] if pages else None)
    about = next((p for p in pages if any(urlparse(p.url or "").path.lower().startswith(a) for a in _ABOUT_PATHS)), None)

    facts: List[SurfaceFact] = []
    if home is not None:
        facts += _text_facts(home, "website", include_name=True)
    facts += _schema_facts(orgs)
    if about is not None:
        facts += _text_facts(about, "about_page", include_name=False)
    dir_facts, dir_status = _directory_facts(external_authority)
    pub_facts, pub_status = _publication_facts(external_authority)
    facts += dir_facts + pub_facts
    report.facts = facts

    # Social profiles: the linked set on the site vs the sameAs set in schema, and
    # whether each handle plausibly belongs to this brand.
    site_social = _social_links(pages)
    schema_same: Dict[str, str] = {}
    for _u, org in orgs:
        same = org.get("sameAs")
        for link in same if isinstance(same, list) else [same] if same else []:
            text = _as_text(link)
            for social, label in _SOCIAL_HOSTS.items():
                if _host(text) == social or _host(text).endswith("." + social):
                    schema_same.setdefault(label, text)
    conflicts: List[SurfaceConflict] = []
    for label in sorted(set(site_social) | set(schema_same)):
        a, b = site_social.get(label), schema_same.get(label)
        if a and b and _handle(a) and _handle(b) and _handle(a) != _handle(b):
            conflicts.append(SurfaceConflict(
                kind="social_links", severity="HIGH",
                left=SurfaceFact(surface="website", field=f"{label} profile", value=a),
                right=SurfaceFact(surface="structured_data", field=f"{label} profile", value=b),
                explanation=f"The site links one {label} profile and the schema sameAs names another.",
            ))
    brand_key = re.sub(r"[^a-z0-9]", "", _norm_name(brand_name or ""))
    for label, link in {**schema_same, **site_social}.items():
        handle = re.sub(r"[^a-z0-9]", "", _handle(link))
        if brand_key and handle and brand_key[:6] not in handle and handle[:6] not in brand_key:
            report.ambiguity.append(f"{label} handle '{_handle(link)}' does not resemble the brand name.")

    # Duplicate entities: several organisation nodes that disagree on name or @id.
    names = {}
    for url, org in orgs:
        name = _as_text(org.get("name"))
        if name:
            names.setdefault(_norm_name(name), (name, url))
    distinct = list(names.values())
    for i in range(1, len(distinct)):
        if not _names_agree(distinct[0][0], distinct[i][0]):
            conflicts.append(SurfaceConflict(
                kind="duplicate_entity", severity="HIGH",
                left=SurfaceFact(surface="structured_data", field="Organization.name", value=distinct[0][0], url=distinct[0][1]),
                right=SurfaceFact(surface="structured_data", field="Organization.name", value=distinct[i][0], url=distinct[i][1]),
                explanation="Two Organization entities with different names: engines may treat them as two organisations.",
            ))

    # Pairwise comparison across surface families.
    compared = 0
    agreed = 0
    kinds = {"name": "name", "description": "description", "category": "category", "location": "location",
             "founding_year": "founding_date", "phone": "phone", "email": "email", "website": "website"}
    severity = {"name": "HIGH", "founding_year": "HIGH", "location": "MEDIUM", "phone": "MEDIUM",
                "email": "LOW", "website": "HIGH", "description": "LOW", "category": "MEDIUM"}
    for i, left in enumerate(facts):
        for right in facts[i + 1:]:
            if left.field != right.field or left.surface == right.surface:
                continue
            verdict = _agree(left.field, left.value, right.value)
            if verdict is None:
                continue
            compared += 1
            if verdict:
                agreed += 1
            else:
                conflicts.append(SurfaceConflict(
                    kind=kinds[left.field], severity=severity[left.field], left=left, right=right,
                    explanation=f"{left.surface} and {right.surface} state different {left.field.replace('_', ' ')} values.",
                ))
    report.compared_pairs = compared
    report.agreeing_pairs = agreed
    report.consistency_score = round(agreed / compared * 100.0, 1) if compared else None
    report.conflicts = conflicts

    if not any(f.field == "name" for f in facts):
        report.ambiguity.append("No surface states an organisation name; the entity cannot be resolved.")
    elif brand_key and len(brand_key) <= 3:
        report.ambiguity.append("The brand name is very short and likely shared with other entities.")

    def status(surface: str, n: int, observed_note: str, missing: str = "NOT_FOUND", note: str = "") -> SurfaceStatus:
        return SurfaceStatus(surface=surface, status="OBSERVED" if n else missing, facts=n, note=observed_note if n else note)

    count = lambda fam: sum(1 for f in facts if _surface_family(f.surface) == fam)
    report.surfaces = [
        status("website", count("website"), "Homepage title, meta description and visible contact text."),
        status("structured_data", count("structured_data"), "First Organization/LocalBusiness JSON-LD node.",
               note="No Organization JSON-LD found."),
        status("about_page", count("about_page"), "About/company page text.", note="No about or company page was crawled."),
        SurfaceStatus(surface="social_profiles", status="OBSERVED" if (site_social or schema_same) else "NOT_FOUND",
                      facts=len(set(site_social) | set(schema_same)),
                      note="Profile links on the site and in sameAs. Profile pages are not fetched; handles are compared."),
        SurfaceStatus(surface="directories", status=dir_status, facts=len(dir_facts),
                      note="Stored listings from the authority connector." if dir_facts else
                      "Authority connector not connected." if dir_status == "NOT_CONNECTED" else "No stored listings."),
        SurfaceStatus(surface="external_publications", status=pub_status, facts=len(pub_facts),
                      note="Publications supplied by the authority connector." if pub_facts else
                      "No publication source is connected."),
    ]
    report.entities = _inventory(pages, brand_name)
    return report
