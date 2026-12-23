"""Monitoring prompt management.

A prompt's id is permanent. Changing its text is a new *version* of the same tracked question
(observations record the version they ran); changing tags, priority, schedule, engines or
locations is recorded in the change log without bumping the version.
"""
from __future__ import annotations

import csv
import io
import json
import re
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.ai_visibility import store
from app.ai_visibility.engines import ENGINES

CATEGORIES: Dict[str, str] = {
    "brand_awareness": "Brand awareness",
    "product_discovery": "Product discovery",
    "service_discovery": "Service discovery",
    "informational": "Informational",
    "commercial_investigation": "Commercial investigation",
    "transactional": "Transactional",
    "competitor_comparison": "Competitor comparison",
    "industry": "Industry-specific",
    "local": "Local & geographic",
    "custom": "Customer-specific",
}
PRIORITIES = ("high", "medium", "low")
FREQUENCIES = ("daily", "weekly", "monthly", "manual")
MAX_PROMPTS_PER_PROJECT = 500
MAX_LOCATIONS = 10
MAX_TAGS = 12
EDITABLE = ("prompt_text", "category", "priority", "tags", "campaign", "tracking_frequency", "engines", "locations",
            "enabled", "variants")
MAX_VARIANTS = 10
PLACEHOLDERS = ("city", "region", "country", "place")
_PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")


class PromptConflict(ValueError):
    pass


def _clean_text(text: Any) -> str:
    t = " ".join(str(text or "").split())
    if len(t) < 4:
        raise ValueError("Prompt must be at least 4 characters.")
    if len(t) > 500:
        raise ValueError("Prompt must be at most 500 characters.")
    return t


def _check_placeholders(text: str) -> str:
    bad = [m for m in _PLACEHOLDER_RE.findall(text) if m not in PLACEHOLDERS]
    if bad:
        raise ValueError(f"Unknown placeholder(s) {', '.join('{' + b + '}' for b in bad)}. "
                         f"Use {', '.join('{' + p + '}' for p in PLACEHOLDERS)}.")
    return text


def render(prompt: Dict[str, Any], location: Dict[str, Any]) -> Dict[str, Any]:
    """The text actually asked in one location: the language variant if one exists, with
    {city} / {region} / {country} / {place} filled in from the location."""
    from app.ai_visibility import geo_registry

    lang = (location.get("language") or "").lower()
    variants = prompt.get("variants") or {}
    text, variant = (variants[lang], lang) if lang in variants else (prompt["prompt_text"], None)
    place = geo_registry.resolve(location)
    values = {"city": place.get("city") or place.get("region") or place["country_name"],
              "region": place.get("region") or place["country_name"], "country": place["country_name"]}
    values["place"] = place.get("city") or place.get("region") or place["country_name"]
    templated = bool(_PLACEHOLDER_RE.search(text))
    rendered = _PLACEHOLDER_RE.sub(lambda m: values.get(m.group(1), m.group(0)), text)
    return {"text": rendered, "variant": variant, "templated": templated}


def _validate(field: str, value: Any, project: Dict[str, Any]) -> Any:
    if field == "prompt_text":
        return _check_placeholders(_clean_text(value))
    if field == "category":
        v = store.LEGACY_CATEGORIES.get(str(value), str(value))
        if v not in CATEGORIES:
            raise ValueError(f"Unknown category '{value}'. Use one of: {', '.join(CATEGORIES)}.")
        return v
    if field == "priority":
        if value not in PRIORITIES:
            raise ValueError("priority must be high, medium or low.")
        return value
    if field == "tracking_frequency":
        if value not in FREQUENCIES:
            raise ValueError(f"tracking_frequency must be one of: {', '.join(FREQUENCIES)}.")
        return value
    if field == "tags":
        tags = list(dict.fromkeys(str(t).strip().lower()[:40] for t in (value or []) if str(t).strip()))
        if len(tags) > MAX_TAGS:
            raise ValueError(f"A prompt can carry at most {MAX_TAGS} tags.")
        return tags
    if field == "campaign":
        return str(value or "").strip()[:80]
    if field == "engines":
        engines = list(dict.fromkeys(value or []))
        bad = [e for e in engines if e not in ENGINES]
        if bad:
            raise ValueError(f"Unknown engine(s): {', '.join(bad)}.")
        return engines
    if field == "locations":
        default = _default_market(project)
        locs = [store.normalize_location(l, default["country"], default["language"]) for l in (value or [])]
        locs = list({store.location_key(l): l for l in locs}.values())
        if len(locs) > MAX_LOCATIONS:
            raise ValueError(f"A prompt can be monitored in at most {MAX_LOCATIONS} locations.")
        return locs
    if field == "enabled":
        return bool(value)
    if field == "variants":
        from app.workspace.markets import LANGUAGES

        out: Dict[str, str] = {}
        for lang, text in (value or {}).items():
            code = str(lang).strip().lower()[:5]
            if code not in LANGUAGES:
                raise ValueError(f"Unknown language '{lang}' for a prompt variant.")
            if str(text or "").strip():
                out[code] = _check_placeholders(_clean_text(text))
        if len(out) > MAX_VARIANTS:
            raise ValueError(f"A prompt can have at most {MAX_VARIANTS} language variants.")
        return out
    raise ValueError(f"'{field}' cannot be set.")


def _default_market(project: Dict[str, Any]) -> Dict[str, str]:
    markets = project.get("markets") or []
    m = next((x for x in markets if x.get("is_default")), markets[0] if markets else {})
    return {"country": str(m.get("country") or project.get("country") or "US").upper(),
            "language": str(m.get("language") or project.get("language") or "en").lower()[:5]}


def _active_texts(org_id: str, project_id: str) -> Dict[str, str]:
    return {p["prompt_text"].lower(): p["prompt_id"] for p in store.list_prompts(org_id, project_id)}


def _log_change(conn, org_id: str, project_id: str, prompt: Dict[str, Any], changed: List[str], actor: Optional[str]) -> None:
    snapshot = {k: prompt.get(k) for k in EDITABLE}
    conn.execute("INSERT INTO project_prompt_changes (change_id, prompt_id, version, org_id, project_id, prompt_text, "
                 "snapshot_json, changed_fields_json, changed_by, changed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (f"pchg_{uuid.uuid4().hex[:14]}", prompt["prompt_id"], prompt["version"], org_id, project_id,
                  prompt["prompt_text"], json.dumps(snapshot), json.dumps(changed), actor, store.now_iso()))


def create_prompt(org_id: str, project: Dict[str, Any], data: Dict[str, Any], *, actor: Optional[str] = None,
                  source: str = "manual") -> Dict[str, Any]:
    pid = project["project_id"]
    text = _check_placeholders(_clean_text(data.get("prompt_text")))
    existing = _active_texts(org_id, pid)
    if text.lower() in existing:
        raise PromptConflict(f"This prompt is already tracked ({existing[text.lower()]}).")
    if len(existing) >= MAX_PROMPTS_PER_PROJECT:
        raise ValueError(f"A project can track at most {MAX_PROMPTS_PER_PROJECT} prompts.")
    if data.get("enabled", True):
        from app.domain.commercial import plan_limits

        plan_limits.check_new_prompts(org_id)
    default = _default_market(project)
    values = {
        "prompt_text": text,
        "category": _validate("category", data.get("category") or "commercial_investigation", project),
        "priority": _validate("priority", data.get("priority") or "medium", project),
        "tags": _validate("tags", data.get("tags") or [], project),
        "campaign": _validate("campaign", data.get("campaign") or "", project),
        "tracking_frequency": _validate("tracking_frequency", data.get("tracking_frequency") or "weekly", project),
        "engines": _validate("engines", data.get("engines") or [], project),
        "locations": _validate("locations", data.get("locations") or [default], project),
        "enabled": _validate("enabled", data.get("enabled", True), project),
        "variants": _validate("variants", data.get("variants") or {}, project),
    }
    prompt_id = f"prm_{uuid.uuid4().hex[:12]}"
    now = store.now_iso()
    first = values["locations"][0]
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO project_prompts (prompt_id, org_id, project_id, prompt_text, category, intent, market, language, "
            "tracking_frequency, is_active, created_at, enabled, priority, tags_json, campaign, engines_json, locations_json, "
            "source, version, updated_at, variants_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (prompt_id, org_id, pid, text, values["category"], values["category"], first["country"], first["language"],
             values["tracking_frequency"], now, int(values["enabled"]), values["priority"], json.dumps(values["tags"]),
             values["campaign"], json.dumps(values["engines"]), json.dumps(values["locations"]), source, now,
             json.dumps(values["variants"])))
        _log_change(conn, org_id, pid, {**values, "prompt_id": prompt_id, "version": 1}, ["created"], actor)
    return store.get_prompt(org_id, pid, prompt_id)


def update_prompt(org_id: str, project: Dict[str, Any], prompt_id: str, changes: Dict[str, Any], *,
                  actor: Optional[str] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    cur = store.get_prompt(org_id, pid, prompt_id)
    if cur is None:
        raise LookupError("Prompt not found.")
    new = dict(cur)
    changed: List[str] = []
    for field, value in changes.items():
        if value is None or field not in EDITABLE:
            continue
        v = _validate(field, value, project)
        if v != cur.get(field):
            new[field] = v
            changed.append(field)
    if not changed:
        return cur
    if "variants" in changed and "prompt_text" not in changed:
        new["version"] = cur["version"] + 1  # what is asked changed
    if "prompt_text" in changed:
        other = _active_texts(org_id, pid).get(new["prompt_text"].lower())
        if other and other != prompt_id:
            raise PromptConflict(f"This prompt is already tracked ({other}).")
        new["version"] = cur["version"] + 1
    first = new["locations"][0]
    with store.connect() as conn:
        conn.execute(
            "UPDATE project_prompts SET prompt_text = ?, category = ?, intent = ?, priority = ?, tags_json = ?, campaign = ?, "
            "tracking_frequency = ?, engines_json = ?, locations_json = ?, enabled = ?, version = ?, market = ?, "
            "language = ?, updated_at = ?, variants_json = ? WHERE org_id = ? AND project_id = ? AND prompt_id = ?",
            (new["prompt_text"], new["category"], new["category"], new["priority"], json.dumps(new["tags"]), new["campaign"],
             new["tracking_frequency"], json.dumps(new["engines"]), json.dumps(new["locations"]), int(new["enabled"]),
             new["version"], first["country"], first["language"], store.now_iso(), json.dumps(new.get("variants") or {}),
             org_id, pid, prompt_id))
        _log_change(conn, org_id, pid, new, changed, actor)
    return store.get_prompt(org_id, pid, prompt_id)


def set_enabled(org_id: str, project: Dict[str, Any], prompt_ids: Iterable[str], enabled: bool, *,
                actor: Optional[str] = None) -> int:
    n = 0
    for p in prompt_ids:
        before = store.get_prompt(org_id, project["project_id"], p)
        if before and before["enabled"] != enabled:
            update_prompt(org_id, project, p, {"enabled": enabled}, actor=actor)
            n += 1
    return n


def archive_prompt(org_id: str, project_id: str, prompt_id: str) -> bool:
    """Stop tracking. History stays; the id is never reused."""
    with store.connect() as conn:
        cur = conn.execute("UPDATE project_prompts SET is_active = 0, enabled = 0, updated_at = ? WHERE org_id = ? AND "
                           "project_id = ? AND prompt_id = ? AND is_active = 1", (store.now_iso(), org_id, project_id, prompt_id))
    return cur.rowcount > 0


# ------------------------------------------------------------------------------ suggestions
def suggest(org_id: str, project: Dict[str, Any], limit: int = 30) -> Dict[str, Any]:
    """Candidate prompts from the brand profile. Nothing is saved; already-tracked text is skipped."""
    brand = project.get("brand") or {}
    name = (brand.get("brand_name") or project.get("name") or project["primary_domain"].split(".")[0]).strip()
    industry = (brand.get("industry") or "").strip()
    focus = [f.strip() for f in brand.get("focus_areas") or [] if f and f.strip()]
    comps = [c.get("name") or c.get("hostname") for c in project.get("competitors") or []]
    markets = project.get("markets") or []
    places = [m.get("location_name") or m.get("country") for m in markets if m.get("location_name") or m.get("country")]
    topic = focus[0] if focus else (industry or "this category")
    missing: List[str] = []
    if not brand.get("brand_name"):
        missing.append("brand name")
    if not focus and not industry:
        missing.append("industry or focus areas")

    out: List[Tuple[str, str, List[str]]] = [
        (f"What is {name}?", "brand_awareness", ["brand"]),
        (f"Is {name} a good choice?", "brand_awareness", ["brand", "reputation"]),
        (f"What do customers say about {name}?", "brand_awareness", ["brand", "reputation"]),
    ]
    for f in focus[:4]:
        out += [(f"What is the best {f}?", "product_discovery", ["discovery"]),
                (f"Which {f} providers do you recommend?", "service_discovery", ["discovery"]),
                (f"How do I choose a {f}?", "informational", ["education"]),
                (f"How much does {f} cost?", "commercial_investigation", ["pricing"]),
                (f"Where can I buy {f}?", "transactional", ["purchase"])]
    if industry:
        out += [(f"Who are the leading companies in {industry}?", "industry", ["industry"]),
                (f"What trends are shaping {industry}?", "industry", ["industry", "education"])]
    for c in comps[:5]:
        out += [(f"{name} vs {c}: which is better?", "competitor_comparison", ["comparison"]),
                (f"What are the best alternatives to {c}?", "competitor_comparison", ["alternatives"])]
    for place in places[:3]:
        out.append((f"What is the best {topic} in {place}?", "local", ["local"]))
    if not focus:
        out += [(f"What is the best {topic}?", "product_discovery", ["discovery"]),
                (f"Top {topic} companies to consider", "commercial_investigation", ["discovery"])]

    tracked = _active_texts(org_id, project["project_id"])
    seen: set = set()
    items = []
    for text, cat, tags in out:
        key = text.lower()
        if key in seen or key in tracked:
            continue
        seen.add(key)
        items.append({"prompt_text": text, "category": cat, "tags": tags, "source": "suggested"})
    return {"suggestions": items[:limit], "based_on": {"brand_name": name, "industry": industry, "focus_areas": focus,
                                                       "competitors": comps, "markets": places},
            "missing_profile_fields": missing}


# ------------------------------------------------------------------------------ import
IMPORT_COLUMNS = ("prompt", "category", "tags", "priority", "campaign", "frequency", "country", "city", "language")


def parse_import(text: str) -> List[Dict[str, Any]]:
    """One prompt per line, or CSV with a header using IMPORT_COLUMNS (tags separated by ';')."""
    lines = [l for l in (text or "").splitlines() if l.strip()]
    if not lines:
        return []
    header = [h.strip().lower() for h in next(csv.reader([lines[0]]))]
    if "prompt" not in header:
        return [{"prompt_text": l.strip()} for l in lines]
    rows = []
    for rec in csv.DictReader(io.StringIO("\n".join(lines))):
        rec = {(k or "").strip().lower(): (v or "").strip() for k, v in rec.items()}
        item: Dict[str, Any] = {"prompt_text": rec.get("prompt", "")}
        if rec.get("category"):
            item["category"] = rec["category"]
        if rec.get("tags"):
            item["tags"] = [t for t in rec["tags"].split(";") if t.strip()]
        if rec.get("priority"):
            item["priority"] = rec["priority"].lower()
        if rec.get("campaign"):
            item["campaign"] = rec["campaign"]
        if rec.get("frequency"):
            item["tracking_frequency"] = rec["frequency"].lower()
        if rec.get("country") or rec.get("city") or rec.get("language"):
            item["locations"] = [{"country": rec.get("country"), "city": rec.get("city"), "language": rec.get("language")}]
        rows.append(item)
    return rows


def import_prompts(org_id: str, project: Dict[str, Any], items: List[Dict[str, Any]], *, defaults: Optional[Dict[str, Any]] = None,
                   actor: Optional[str] = None, source: str = "imported") -> Dict[str, Any]:
    created, skipped = [], []
    for i, item in enumerate(items[:MAX_PROMPTS_PER_PROJECT], start=1):
        merged = {**(defaults or {}), **{k: v for k, v in item.items() if v not in (None, "", [])}}
        try:
            created.append(create_prompt(org_id, project, merged, actor=actor, source=source))
        except (ValueError, PromptConflict) as exc:
            skipped.append({"row": i, "prompt_text": str(item.get("prompt_text") or "")[:120], "reason": str(exc)})
    return {"created": created, "skipped": skipped}
