"""What Ask AI can do for the user: the options it offers and the work behind each click.

``loop.investigate`` is the brain: it looks at the project and decides what to say and offer. This
module is the hands. It never acts on free text alone: work starts when the user clicks an option,
and anything that spends credits needs a single-use confirmation issued by the server with the
price on it. ``detect`` is only the fallback for when no AI model is available.

    "audit my site" -> choose_audit -> [connect a missing tool] -> confirm (cost) -> start_audit

Plans, credits, permissions and connections are read live for every step, so an option is only
offered as available when the same request would be accepted by the API.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from fastapi import HTTPException

from app.ask_ai import store
from app.ask_ai.schemas import AgentAction, AgentOption, AgentPrompt

logger = logging.getLogger("dristik.ask_ai.agent")

Turn = Tuple[str, AgentPrompt]
StartAudit = Callable[[Dict[str, Any]], Awaitable[str]]

ACTIVE_STATUSES_END = {"completed", "failed", "stopped", "cancelled", "paused"}


# ---------------------------------------------------------------- audit presets

@dataclass(frozen=True)
class AuditPreset:
    id: str
    label: str
    tier: str
    pages: int
    pillars: Tuple[str, ...]
    crawl_profile: str
    summary: str


PRESETS: Dict[str, AuditPreset] = {p.id: p for p in (
    AuditPreset("quick", "Quick scan", "basic", 5, ("seo", "geo", "aeo", "cro"), "quick",
                "Fast technical check of a few pages."),
    AuditPreset("full", "Full audit", "growth", 25, ("seo", "geo", "aeo", "cro"), "standard",
                "SEO, GEO, AEO and CRO with AI specialists."),
    AuditPreset("seo", "Only SEO", "starter", 10, ("seo",), "standard",
                "Search engine issues only, with AI specialists."),
    AuditPreset("geo", "Only GEO & AEO", "growth", 10, ("geo", "aeo"), "standard",
                "How ready your pages are to be used in AI answers."),
)}


def _quote(preset: AuditPreset) -> int:
    from app.domain.commercial.tiers import estimate_audit_quote

    return int(estimate_audit_quote(preset.tier, preset.pages, audit_depth="light")["required_credits"])


def _tier(preset: AuditPreset) -> Any:
    from app.domain.commercial.tiers import get_tier_spec

    return get_tier_spec(preset.tier)


# ---------------------------------------------------------------- live account state

def _can(user: Any, permission: str) -> bool:
    from app.identity.authorizer import Authorizer

    return Authorizer.can_perform(user, permission)


def _billing(user: Any) -> Dict[str, Any]:
    from app.core.config import settings
    from app.identity.store import get_store

    role = getattr(getattr(user, "role", None), "value", getattr(user, "role", None))
    free = not settings.ENFORCE_CREDITS or role == "system_admin" or bool(getattr(user, "is_system", False))
    org = get_store().get_organization(user.org_id)
    return {
        "charged": not free,
        "credits": int(get_store().get_credit_balance(user.org_id)),
        "plan": str((dict(org).get("plan") if org else None) or "free_scan"),
    }


def _ai_ready() -> bool:
    from app.core.config import settings

    return settings.llm_configuration_error() is None


def _linked(org_id: str, provider: str) -> bool:
    if provider == "dataforseo":
        from app.research.client import connected

        return connected(org_id)
    from app.workspace.connections import provider_connection

    return bool(provider_connection(org_id, provider)["linked"])


def _preset_problem(user: Any, preset: AuditPreset, billing: Dict[str, Any]) -> Optional[str]:
    """Why this audit cannot start now, or None."""
    if not _can(user, "mission:create"):
        return "Your role cannot start audits. Ask an admin of your organization."
    if preset.tier != "basic" and not _ai_ready():
        return "Needs an AI model, which is not set up on this workspace."
    cost = _quote(preset)
    if billing["charged"] and billing["credits"] < cost:
        return f"Needs {cost} credits; you have {billing['credits']}."
    return None


# ---------------------------------------------------------------- understanding the request

_TYPOS = re.compile(r"\b(aduit|aduti|audti|auidt|adit|audt|auit|udit)(s|ed|ing)?\b")
_STRONG_RUN = re.compile(r"\b(run|start|launch|begin|perform|conduct)\b(\W+\w+){0,4}?\W+(audit|scan)\b")
_WEAK_RUN = re.compile(
    r"\b(do|new|need|want|give me|make|create)\b(\W+\w+){0,4}?\W+(audit|scan)\b"
    r"|^(please |can you |could you |i want to |i want you to )*(audit|scan)\b"
    r"|^(please |can you |could you |i want to |i want you to )*(check|analy[sz]e|crawl)\W+(my|our|the|this)\W+(web ?site|site|domain)\b"
)
_PAST = re.compile(r"\b(latest|last|previous|recent|explain|summar\w*|results?|compare|findings?|reports?|dashboard|trends?|"
                   r"status|progress|running|history|why|what|how|when)\b")
_STATUS = re.compile(r"\b(audit|scan)s?\b.*\b(status|progress|running|finished|done|ready|going)\b"
                     r"|\b(status|progress|running)\b.*\b(audit|scan)s?\b|\bhow far\b.*\b(audit|scan)\b")
_PLAN = re.compile(r"\b(credits?|subscription|billing|upgrade)\b|\b(my|our|which|what|current)\W+plan\b(?!\W+for)")
_MENU = re.compile(r"^(hi|hello|hey|help|start|menu|options)\W*$|\bwhat (can|could) (i|you|we) do\b|\bwhat.{0,20}\bavailable\b")
_CONNECT = re.compile(r"\b(connect|integrate|link up)\b")
_HOST = re.compile(r"(?<![@\w.-])((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24})\b")
_FILE_TLDS = {"txt", "md", "csv", "json", "xml", "html", "htm", "pdf", "js", "css", "php", "png", "jpg"}

_PROVIDER_WORDS: Tuple[Tuple[str, str], ...] = (
    (r"search console|\bgsc\b", "google_search_console"),
    (r"analytics|\bga4?\b", "google_analytics_4"),
    (r"business profile|\bgbp\b|\bgmb\b", "google_business_profile"),
    (r"\bbing\b", "bing_webmaster"),
    (r"data ?for ?seo", "dataforseo"),
    (r"word ?press", "wordpress_self_hosted"),
    (r"shopify", "shopify"),
    (r"slack", "slack"),
    (r"git ?hub", "github"),
)


@dataclass(frozen=True)
class Feature:
    label: str
    pattern: str
    href: str
    blurb: str
    provider: Optional[str] = None
    gate: Optional[str] = None


FEATURES: Dict[str, Feature] = {
    "keywords": Feature("Keyword Research", r"\bkeywords?( research| ideas)?\b", "/seo/keyword-research",
                        "Find search terms, volumes and gaps.", "dataforseo"),
    "rankings": Feature("Position Tracking", r"\b(rank(ing)?s?|positions?)( tracking)?\b", "/seo/position-tracking",
                        "Track where you rank over time.", "dataforseo"),
    "backlinks": Feature("Backlinks", r"\bback ?links?\b", "/seo/backlink-research",
                         "See who links to you and review risky links.", "dataforseo"),
    "performance": Feature("Search Performance", r"\b(search performance|clicks and impressions)\b", "/seo/performance",
                           "Real clicks and impressions from Google.", "google_search_console"),
    "alerts": Feature("Alerts & Monitoring", r"\balerts?\b", "/dashboard/alerts", "Get told when something changes."),
    "schedule": Feature("Scheduled monitoring", r"\b(schedule[ds]?|recurring|every (day|week|month)|weekly|monthly)\b",
                        "/audits/scheduled", "Audit the site automatically.", gate="monitoring"),
    "reports": Feature("Reports & PDFs", r"\b(reports?|pdfs?)\b", "/reports", "Read and download every report."),
}
# Pages the AI may offer to open, besides the tools above.
PAGES: Dict[str, str] = {
    "findings": "/findings",
    "fixes": "/remediation",
    "roadmap": "/remediation/roadmap",
    "competitors": "/competitors",
    "previous_audits": "/audits",
    "custom_audit": "/audits/new",
    "score_trends": "/dashboard/score-trends",
    "billing": "/billing",
    **{key: f.href for key, f in FEATURES.items()},
}
_PRICE = re.compile(r"\d[\d,.]*\W{0,3}(\w+\W+)?credits?\b|[$€£₹]\s?\d|\bfree\b", re.IGNORECASE)
_OPEN_VERB = re.compile(r"^(please |can you )?(open|show|go to|take me to|find|track|check|see|get|set up|start)\b")


def normalize(message: str) -> str:
    return _TYPOS.sub(r"audit\2", (message or "").lower()).strip()


def detect(message: str) -> Optional[Dict[str, str]]:
    """The tool a message clearly asks for, or None when it should be answered as a question."""
    text = normalize(message)
    if not text or len(text) > 400:
        return None
    if _CONNECT.search(text):
        for pattern, provider in _PROVIDER_WORDS:
            if re.search(pattern, text):
                return {"tool": "connect", "provider": provider}
        return {"tool": "connect"}
    if _STRONG_RUN.search(text) and not re.search(r"\b(last|latest|previous|did|when)\b", text):
        return {"tool": "run_audit"}
    if _STATUS.search(text):
        return {"tool": "audit_status"}
    if _WEAK_RUN.search(text) and not _PAST.search(text):
        return {"tool": "run_audit"}
    if _MENU.search(text):
        return {"tool": "menu"}
    if _PLAN.search(text):
        return {"tool": "plan_status"}
    words = text.split()
    if len(words) <= 3 or (len(words) <= 8 and _OPEN_VERB.search(text)):
        for key, feature in FEATURES.items():
            if re.search(feature.pattern, text):
                return {"tool": key}
    return None


def is_own_host(host: str, project: Dict[str, Any]) -> bool:
    """True for this project's domains and their subdomains."""
    from app.ask_ai.context import _norm_host

    own = {_norm_host(project.get("primary_domain") or "")}
    own |= {_norm_host(d.get("hostname") if isinstance(d, dict) else str(d)) for d in project.get("domains") or []}
    own.discard("")
    bare = _norm_host(host)
    return bare in own or any(bare.endswith("." + o) for o in own)


def foreign_host(message: str, project: Dict[str, Any]) -> Optional[str]:
    """A website named in the message that is not one of this project's domains."""
    for host in _HOST.findall(normalize(message)):
        if host.rsplit(".", 1)[-1] not in _FILE_TLDS and not is_own_host(host, project):
            return host
    return None


# ---------------------------------------------------------------- building replies

def _act(option_id: str, label: str, name: str, *, description: str = "", style: str = "secondary",
         problem: Optional[str] = None, **params: str) -> AgentOption:
    return AgentOption(id=option_id, label=label, description=description, style=style,
                       action=AgentAction(name=name, params=params), disabled_reason=problem)


def _go(option_id: str, label: str, href: str, *, description: str = "", style: str = "secondary") -> AgentOption:
    return AgentOption(id=option_id, label=label, description=description, href=href, style=style)


def _say(option_id: str, label: str, message: str) -> AgentOption:
    return AgentOption(id=option_id, label=label, message=message)


_CREDITS = _go("credits", "Get more credits", "/billing")
_CANCEL = _act("cancel", "Cancel", "cancel")


def _cost_text(billing: Dict[str, Any], cost: int) -> str:
    return f"{cost} credits" if billing["charged"] else "no credits charged"


class Agent:
    """One chat turn for one user in one project."""

    def __init__(self, user: Any, user_id: str, project: Dict[str, Any], start_audit: StartAudit):
        self.user = user
        self.user_id = user_id
        self.project = project
        self.org_id = user.org_id
        self.project_id = project["project_id"]
        self.domain = project["primary_domain"]
        self._start_audit = start_audit

    async def run_action(self, action: AgentAction) -> Turn:
        p = action.params
        if action.name == "choose_audit":
            return self.choose_audit()
        if action.name == "configure_audit":
            return self.configure_audit(p.get("preset", ""), skip_connect=p.get("skip_connect") == "1")
        if action.name == "start_audit":
            return await self.start_audit(p.get("confirm_id", ""))
        if action.name == "open_tool":
            return self.open_tool(p.get("tool", ""))
        if action.name == "connect":
            return self.connect(p.get("provider"))
        if action.name == "audit_status":
            return self.audit_status()
        if action.name == "plan_status":
            return self.plan_status()
        if action.name == "cancel":
            return "Okay, nothing was started. What would you like to do instead?", self.menu()[1]
        return self.menu()

    def run_tool(self, tool: str, *, message: str = "", provider: Optional[str] = None) -> Turn:
        if tool == "run_audit":
            other = foreign_host(message, self.project)
            return self.other_site(other) if other else self.choose_audit()
        if tool == "audit_status":
            return self.audit_status()
        if tool == "plan_status":
            return self.plan_status()
        if tool == "connect":
            return self.connect(provider)
        if tool in FEATURES:
            return self.open_tool(tool)
        return self.menu()

    # -- the AI's facts and options

    def account_facts(self) -> Dict[str, Any]:
        billing = _billing(self.user)
        return {
            "plan": billing["plan"],
            "credits": billing["credits"] if billing["charged"] else "audits are not charged on this account",
            "audits": [{
                "preset": p.id, "name": p.label, "covers": list(p.pillars), "max_pages": p.pages,
                "price_credits": _quote(p) if billing["charged"] else 0,
                "uses_search_console": _tier(p).features.enable_ga4_gsc,
                "includes_live_ai_engine_checks": _tier(p).features.enable_live_geo_probes,
                "cannot_start_because": _preset_problem(self.user, p, billing),
            } for p in PRESETS.values()],
            "connected_tools": {key: _linked(self.org_id, key) for key in
                                ("google_search_console", "google_analytics_4", "dataforseo", "bing_webmaster")},
            "scheduled_monitoring_unavailable_because": self._gate_problem(FEATURES["schedule"]),
        }

    def offer(self, options: Any) -> Optional[AgentPrompt]:
        """Buttons for the options the AI wrote. Only known actions pass; price and limits are added here."""
        billing = _billing(self.user)
        out: List[AgentOption] = []
        for i, raw in enumerate(options if isinstance(options, list) else []):
            if not isinstance(raw, dict) or len(out) >= 4:
                continue
            # A price the AI wrote could be wrong, so any text naming one is dropped; the real price is added below.
            label, why = (("" if _PRICE.search(t) else t) for t in
                          (str(raw.get("label") or "").strip()[:80], str(raw.get("why") or "").strip()[:220]))
            do, oid = raw.get("do"), f"opt{i}"
            if do == "audit" and raw.get("preset") in PRESETS:
                preset = PRESETS[raw["preset"]]
                facts = f"Up to {preset.pages} pages, {_cost_text(billing, _quote(preset))}."
                if label and preset.label.lower() not in label.lower():
                    facts = f"{preset.label}: up{facts[2:]}"
                out.append(_act(oid, label or preset.label, "configure_audit", preset=preset.id,
                                description=f"{why} {facts}".strip(), problem=_preset_problem(self.user, preset, billing)))
            elif do == "connect":
                from app.connectors import catalog

                provider = str(raw.get("provider") or "")
                spec = catalog.get_spec(provider)
                if spec is not None and not _linked(self.org_id, provider):
                    out.append(_act(oid, label or f"Connect {spec.label}", "connect", provider=provider, description=why))
            elif do == "open" and raw.get("page") in PAGES:
                page = raw["page"]
                if page in FEATURES:  # goes through the plan and connection check first
                    out.append(_act(oid, label or FEATURES[page].label, "open_tool", tool=page, description=why))
                else:
                    out.append(_go(oid, label or page.replace("_", " ").capitalize(), PAGES[page], description=why))
            elif do == "ask" and str(raw.get("message") or "").strip():
                out.append(AgentOption(id=oid, label=label or str(raw["message"])[:80], description=why,
                                       message=str(raw["message"]).strip()[:500]))
            elif do == "audit_status" and self._running_audits():
                out.append(_act(oid, label or "Check running audits", "audit_status", description=why))
        quick = PRESETS["quick"]
        audits = [o for o in out if o.action and o.action.name == "configure_audit"]
        if audits and all(o.disabled_reason for o in audits) and not _preset_problem(self.user, quick, billing):
            # The AI offered only audits this account cannot start; show the one it can.
            out.append(_act("quick", quick.label, "configure_audit", preset=quick.id,
                            description=f"Up to {quick.pages} pages, {_cost_text(billing, _quote(quick))}."))
        if not out:
            return None
        first = next((o for o in out if not o.disabled_reason), None)
        if first:
            first.style = "primary"
        if billing["charged"] and any("credits" in (o.disabled_reason or "") for o in out):
            out.append(_CREDITS.model_copy())
        return AgentPrompt(kind="suggestions", options=out)

    # -- menu / plan

    def menu(self) -> Turn:
        return (
            f"Hi! I'm working on **{self.project['name']}** (`{self.domain}`). Pick something, or just type what you need.",
            AgentPrompt(kind="menu", options=[
                _act("audit", "Audit my website", "choose_audit", style="primary"),
                _say("problems", "What should I fix first?", "What should I fix first, in simple terms?"),
                _act("status", "Check running audits", "audit_status"),
                _go("reports", "Open reports & PDFs", "/reports"),
                _act("connect", "Connect a tool", "connect"),
                _act("plan", "See my plan and credits", "plan_status"),
            ]),
        )

    def plan_status(self) -> Turn:
        billing = _billing(self.user)
        credits = f"**{billing['credits']} credits**" if billing["charged"] else "audits that are **not charged** on this account"
        plan = billing["plan"].replace("_", " ").replace("-", " ")
        blocked = {p.id: _preset_problem(self.user, p, billing) for p in PRESETS.values()}
        lines = [f"You are on the **{plan}** plan with {credits}. For `{self.domain}`:", ""]
        for preset in PRESETS.values():
            state = blocked[preset.id] or f"available ({_cost_text(billing, _quote(preset))})"
            lines.append(f"- **{preset.label}**: {state}")
        options = [_act("audit", "Choose an audit", "choose_audit", style="primary")]
        if billing["charged"]:
            options.append(_CREDITS)
        options.append(_act("connect", "Connect a tool", "connect"))
        return "\n".join(lines), AgentPrompt(kind="plan", options=options)

    # -- audits

    def other_site(self, host: str) -> Turn:
        return (
            f"`{host}` is not part of this project. Each website has its own project so results never mix.",
            AgentPrompt(kind="blocked", options=[
                _go("new-project", "Add it as a new project", "/projects?new=1", style="primary"),
                _act("audit-own", f"Audit {self.domain} instead", "choose_audit"),
            ]),
        )

    def choose_audit(self) -> Turn:
        billing = _billing(self.user)
        options: List[AgentOption] = []
        for preset in PRESETS.values():
            live = _tier(preset).features.enable_live_geo_probes
            note = "" if live or preset.id != "geo" else " Live checks inside ChatGPT or Perplexity are not included."
            options.append(_act(
                preset.id, preset.label, "configure_audit", preset=preset.id,
                description=f"{preset.summary}{note} Up to {preset.pages} pages, {_cost_text(billing, _quote(preset))}.",
                problem=_preset_problem(self.user, preset, billing),
            ))
        available = [o for o in options if not o.disabled_reason]
        if available:
            available[0].style = "primary"
            text = f"Which audit do you want for `{self.domain}`?"
        else:
            text = f"None of these audits can start for `{self.domain}` right now. The reason is shown on each one."
        if billing["charged"]:
            text += f" You have **{billing['credits']} credits**."
            if len(available) < len(options):
                options.append(_CREDITS)
        options.append(_go("custom", "Choose every setting myself", "/audits/new"))
        return text, AgentPrompt(kind="choose_audit", options=options)

    def configure_audit(self, preset_id: str, *, skip_connect: bool = False) -> Turn:
        preset = PRESETS.get(preset_id)
        if preset is None:
            return self.choose_audit()
        billing = _billing(self.user)
        problem = _preset_problem(self.user, preset, billing)
        if problem:
            options = [_act("other", "See other audits", "choose_audit", style="primary")]
            if billing["charged"]:
                options.append(_CREDITS)
            return f"**{preset.label}** can't start: {problem}", AgentPrompt(kind="blocked", options=options)

        needs_google = _tier(preset).features.enable_ga4_gsc
        if needs_google and not skip_connect and not _linked(self.org_id, "google_search_console"):
            return (
                f"**{preset.label}** can use your real Google clicks and impressions, but **Google Search Console** "
                "isn't connected. Connect it now? Without it the audit still runs, and those numbers show as not measured.",
                AgentPrompt(
                    kind="connect", provider="google_search_console",
                    resume=AgentAction(name="configure_audit", params={"preset": preset.id}),
                    options=[
                        AgentOption(id="connect-now", label="Connect now", provider="google_search_console", style="primary"),
                        _act("skip", "Continue without it", "configure_audit", preset=preset.id, skip_connect="1"),
                        _CANCEL,
                    ],
                ),
            )

        cost = _quote(preset)
        confirm_id = store.create_confirmation(
            self.org_id, self.project_id, self.user_id, "start_audit",
            {"preset": preset.id, "credits": cost if billing["charged"] else 0},
        )
        money = f"It costs **{cost} credits** (you have {billing['credits']})." if billing["charged"] else "No credits are charged."
        areas = ", ".join(x.upper() for x in preset.pillars)
        return (
            f"Ready to start a **{preset.label}** of `{self.domain}`: {areas}, up to {preset.pages} pages. {money}",
            AgentPrompt(
                kind="confirm", required_credits=cost if billing["charged"] else 0,
                available_credits=billing["credits"] if billing["charged"] else None,
                options=[
                    _act("start", "Start audit", "start_audit", style="primary", confirm_id=confirm_id),
                    _act("change", "Choose a different audit", "choose_audit"),
                    _CANCEL,
                ],
            ),
        )

    async def start_audit(self, confirm_id: str) -> Turn:
        payload = store.consume_confirmation(self.org_id, self.project_id, self.user_id, "start_audit", confirm_id)
        preset = PRESETS.get(str((payload or {}).get("preset")))
        if payload is None or preset is None:
            return (
                "That confirmation was already used or has expired, so I did not start another audit.",
                AgentPrompt(kind="blocked", options=[
                    _act("status", "Check running audits", "audit_status", style="primary"),
                    _act("again", "Choose an audit", "choose_audit"),
                ]),
            )
        billing = _billing(self.user)
        cost = _quote(preset) if billing["charged"] else 0
        if cost != payload.get("credits"):
            text, prompt = self.configure_audit(preset.id, skip_connect=True)
            return f"The price changed since you were asked, so please confirm again. {text}", prompt
        problem = _preset_problem(self.user, preset, billing)
        if problem:
            return self.configure_audit(preset.id, skip_connect=True)
        try:
            analysis_id = await self._start_audit({
                "website_url": f"https://{self.domain}",
                "project_id": self.project_id,
                "target_pillars": list(preset.pillars),
                "crawl_profile": preset.crawl_profile,
                "max_crawl_pages": preset.pages,
                "audit_tier": preset.tier,
                "audit_depth": "light",
            })
        except HTTPException as exc:
            detail = exc.detail.get("message") if isinstance(exc.detail, dict) else exc.detail
            return (
                f"The audit did not start: {detail}",
                AgentPrompt(kind="blocked", options=[
                    _act("again", "Try again", "configure_audit", preset=preset.id, skip_connect="1", style="primary"),
                    _CREDITS,
                ]),
            )
        return (
            f"Your **{preset.label}** of `{self.domain}` has started. You can keep chatting or leave this page; it keeps running.",
            AgentPrompt(kind="audit_started", analysis_ids=[analysis_id]),
        )

    def _running_audits(self) -> List[Dict[str, Any]]:
        from app.workspace.connections import audits_for_hosts

        hosts = [self.domain, *(d["hostname"] for d in self.project.get("domains") or [] if d.get("hostname"))]
        rows = audits_for_hosts(self.org_id, sorted({h.lower() for h in hosts}), limit=20, project_id=self.project_id)
        return [r for r in rows if str(r.get("status") or "").lower() not in ACTIVE_STATUSES_END]

    def audit_status(self) -> Turn:
        running = self._running_audits()
        if running:
            n = len(running)
            return (
                f"**{n} audit{'s are' if n > 1 else ' is'} running** for this project:",
                AgentPrompt(kind="audit_status", analysis_ids=[r["analysis_id"] for r in running[:3]]),
            )
        return (
            "No audit is running for this project right now.",
            AgentPrompt(kind="audit_status", options=[
                _act("audit", "Start an audit", "choose_audit", style="primary"),
                _go("history", "See previous audits", "/audits"),
            ]),
        )

    # -- tools and connections

    def connect(self, provider: Optional[str]) -> Turn:
        from app.connectors import catalog

        if provider:
            spec = catalog.get_spec(provider)
            if spec is None:
                return self.connect(None)
            if _linked(self.org_id, provider):
                return (
                    f"**{spec.label}** is already connected.",
                    AgentPrompt(kind="navigate", options=[
                        AgentOption(id="manage", label="Manage connection", provider=provider),
                        _act("audit", "Audit my website", "choose_audit"),
                    ]),
                )
            return (
                f"Connect **{spec.label}** in the secure form. Never paste a password or key into this chat.",
                AgentPrompt(kind="connect", provider=provider,
                            resume=AgentAction(name="connect", params={"provider": provider}),
                            options=[AgentOption(id="connect-now", label=f"Connect {spec.label}", provider=provider, style="primary"),
                                     _CANCEL]),
            )
        options = []
        for key in ("google_search_console", "google_analytics_4", "dataforseo", "bing_webmaster"):
            spec = catalog.get_spec(key)
            if spec is not None:
                state = "Connected" if _linked(self.org_id, key) else "Not connected"
                options.append(_act(key, spec.label, "connect", provider=key, description=state))
        options.append(_go("all", "See all integrations", "/integrations"))
        return "Which tool do you want to connect?", AgentPrompt(kind="menu", options=options)

    def _gate_problem(self, feature: Feature) -> Optional[str]:
        if feature.gate != "monitoring":
            return None
        from app.continuous_intelligence import entitlement_for_org

        state = entitlement_for_org(self.org_id)
        return None if state["eligible"] else state["reason"]

    def open_tool(self, tool: str) -> Turn:
        feature = FEATURES.get(tool)
        if feature is None:
            return self.menu()
        open_it = _go("open", f"Open {feature.label}", feature.href, style="primary")
        problem = self._gate_problem(feature)
        if problem:
            return (
                f"**{feature.label}** isn't included for you yet: {problem}",
                AgentPrompt(kind="blocked", options=[
                    _go("upgrade", "See plans", "/billing/plans", style="primary"),
                    _act("audit", "Run a one-time audit instead", "choose_audit"),
                ]),
            )
        if feature.provider and not _linked(self.org_id, feature.provider):
            from app.connectors import catalog

            spec = catalog.get_spec(feature.provider)
            label = spec.label if spec else feature.provider
            return (
                f"**{feature.label}** needs **{label}**, which isn't connected.",
                AgentPrompt(
                    kind="connect", provider=feature.provider,
                    resume=AgentAction(name="open_tool", params={"tool": tool}),
                    options=[
                        AgentOption(id="connect-now", label="Connect now", provider=feature.provider, style="primary"),
                        _go("open", "Open it anyway", feature.href),
                        _CANCEL,
                    ],
                ),
            )
        return f"**{feature.label}** is ready. {feature.blurb}", AgentPrompt(kind="navigate", options=[open_it])
