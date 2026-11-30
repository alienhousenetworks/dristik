"""
Dristik AI Deterministic Semantic Fallback Engine - Enterprise Standard
Provides zero-cost, high-reliability semantic reasoning and Big-4 consulting grade audit structures
grounded strictly in crawled DOM evidence when external LLM APIs are unreachable, unconfigured, or rate-limited.
"""
from typing import Dict, Any, List, Optional, Tuple
from urllib.parse import urlparse
import re
from app.evidence.models import Evidence

class DeterministicFallbackEngine:
    def _extract_brand_name(self, evidence_list: List[Evidence]) -> str:
        """Extract brand/company name dynamically from Schema.org, og:site_name, title, or domain."""
        # 1. Schema.org Organization or WebSite name
        for ev in evidence_list:
            if ev.source_type == "schema" and isinstance(ev.value, dict):
                if ev.value.get("name"):
                    return str(ev.value["name"]).strip()
                if isinstance(ev.value.get("organization"), dict) and ev.value["organization"].get("name"):
                    return str(ev.value["organization"]["name"]).strip()
                if isinstance(ev.value.get("@graph"), list):
                    for node in ev.value["@graph"]:
                        if isinstance(node, dict) and node.get("@type") in ["Organization", "Corporation", "WebSite"] and node.get("name"):
                            return str(node["name"]).strip()

        # 2. Meta og:site_name or application-name
        for ev in evidence_list:
            if ev.source_type == "meta" and isinstance(ev.value, dict):
                site_name = ev.value.get("og:site_name") or ev.value.get("application-name")
                if site_name and len(str(site_name).strip()) > 1:
                    return str(site_name).strip()

        # 3. Derive domain base from URL evidence
        domain_base = ""
        for ev in evidence_list:
            if ev.url:
                netloc = urlparse(ev.url).netloc.lower().replace("www.", "")
                if netloc:
                    domain_base = netloc.split(":")[0].split(".")[0]
                    break

        # 4. Parse meta title with smart delimiter analysis
        for ev in evidence_list:
            if ev.source_type == "meta" and isinstance(ev.value, dict) and "title" in ev.value:
                title = str(ev.value["title"]).strip()
                delims = [" | ", " - ", " – ", " — ", " : ", " · "]
                for d in delims:
                    if d in title:
                        parts = [p.strip() for p in title.split(d) if p.strip()]
                        # Check if any part matches domain_base
                        if domain_base:
                            for p in parts:
                                if domain_base.lower() in p.lower():
                                    return p
                        # Otherwise pick the first clean non-generic part
                        for p in parts:
                            if p.lower() not in ["home", "welcome", "index", "official site"] and len(p) <= 40:
                                return p
                if 0 < len(title) <= 40:
                    return title
                break

        # 5. Fallback to capitalized domain base
        if domain_base:
            return domain_base.capitalize()
        return "Unknown Brand"

    def _extract_meta_description(self, evidence_list: List[Evidence]) -> Optional[str]:
        """Extract author-provided meta description or social summary from evidence."""
        for ev in evidence_list:
            if ev.source_type == "meta" and isinstance(ev.value, dict):
                desc = ev.value.get("description") or ev.value.get("og:description") or ev.value.get("twitter:description")
                if desc and len(str(desc).strip()) > 15:
                    return str(desc).strip()
        return None

    def _extract_headings(self, evidence_list: List[Evidence]) -> Tuple[List[str], List[str], List[str]]:
        """Extract unique H1, H2, and H3 headings from crawled evidence."""
        h1s, h2s, h3s = [], [], []
        for ev in evidence_list:
            txt = (ev.text or "").strip()
            if not txt or len(txt) < 3:
                continue
            if ev.source_type == "h1" and txt not in h1s:
                h1s.append(txt)
            elif ev.source_type == "h2" and txt not in h2s:
                h2s.append(txt)
            elif ev.source_type == "h3" and txt not in h3s:
                h3s.append(txt)
        return h1s, h2s, h3s

    def _extract_primary_cta(self, evidence_list: List[Evidence], intent: Optional[str] = None) -> Optional[str]:
        """Dynamically detect on-page call-to-action button text from DOM evidence."""
        cta_keywords = [
            "get started", "contact us", "contact", "book a demo", "schedule a call", 
            "schedule a consultation", "consultation", "schedule", "demo",
            "request a quote", "request quote", "talk to an expert", "learn more", "get in touch", 
            "explore solutions", "view work", "free trial", "sign up", "hire us",
            "start now", "let's talk", "see our work", "work with us"
        ]
        for ev in evidence_list:
            txt = (ev.text or "").strip()
            if 2 <= len(txt) <= 35:
                low = txt.lower()
                for kw in cta_keywords:
                    if kw in low:
                        return txt
        return None

    def execute_fallback(self, capability: str, evidence_list: List[Evidence], additional_context: str = "") -> Dict[str, Any]:
        """Fail-closed: never emit synthetic or boilerplate fallback output."""
        return {
            "status": "unavailable",
            "unavailable_reason": f"fallback_disabled_for_{capability}",
            "claims": [],
        }
        """
        Synthesizes structured, deep observations based on deterministic rule heuristics and crawled DOM evidence.
        Strictly grounds all brand attributes, value propositions, and services in real crawled page evidence.
        """
        all_texts = " ".join([(ev.text or "") for ev in evidence_list]).lower()
        has_schema = any(ev.source_type == "schema" and ev.value and ev.value.get("has_organization") for ev in evidence_list)
        
        # 1. Dynamic Brand Name Extraction
        biz_name = self._extract_brand_name(evidence_list)

        # 2. Dynamic Evidence & Content Extraction
        meta_desc = self._extract_meta_description(evidence_list)
        h1s, h2s, h3s = self._extract_headings(evidence_list)

        # 3. Intent & Business Model Classification
        # Check if user explicitly declared their site type in the UI
        user_declared_type = None
        match = re.search(r"USER-DECLARED BUSINESS CATEGORY.*?:\s*([a-zA-Z0-9_\-]+)", additional_context, re.IGNORECASE)
        if match:
            user_declared_type = match.group(1).strip().lower()

        if user_declared_type:
            if user_declared_type in ["agency", "consulting", "services", "professional_services"]:
                intent = "agency"
                model = "Professional Services & Strategic Solutions"
                industry = "Technology, Consulting & Professional Digital Services"
                niche = "Enterprise Digital Solutions & Technical Consulting"
            elif user_declared_type in ["saas", "software"]:
                intent = "saas"
                model = "B2B SaaS / Enterprise Software Platform"
                industry = "Software, Cloud & Enterprise Technology"
                niche = "Enterprise Cloud & Software Platform"
            elif user_declared_type in ["ecommerce", "retail", "shop"]:
                intent = "ecommerce"
                model = "Direct-to-Consumer / Online Commerce"
                industry = "Commercial Retail & E-Commerce"
                niche = "Online Retail & Consumer Goods"
            elif user_declared_type in ["enterprise_solutions", "enterprise"]:
                intent = "agency"
                model = "Enterprise Digital Engineering & Solutions"
                industry = "Information Technology & Digital Engineering"
                niche = "Enterprise Digital Engineering & Cloud Solutions"
            elif user_declared_type in ["healthcare", "medical", "clinic"]:
                intent = "agency"
                model = "Healthcare & Clinical Services"
                industry = "Healthcare & Life Sciences"
                niche = "Clinical & Medical Practice Services"
            elif user_declared_type in ["financial_services", "fintech", "legal"]:
                intent = "agency"
                model = "Financial, Legal & Advisory Services"
                industry = "Financial Services & Advisory"
                niche = "Financial & Strategic Advisory"
            elif user_declared_type in ["local_services", "trades"]:
                intent = "lead_generation"
                model = "Local Commercial Services & Trades"
                industry = "Commercial & Local Trade Services"
                niche = "Local Trade & Service Operations"
            elif user_declared_type in ["content_media", "media", "publishing"]:
                intent = "lead_generation"
                model = "Digital Publishing & Content Media"
                industry = "Media & Digital Content"
                niche = "Content Publishing & Audience Engagement"
            else:
                intent = "agency"
                model = "Professional Services & Strategic Solutions"
                industry = "Professional & Commercial Digital Services"
                niche = f"{user_declared_type.capitalize()} Solutions"
        else:
            # Semantic inference when user selected 'Auto-detect with AI'
            ecommerce_transactional_keywords = [
                "add to cart", "shopping cart", "checkout", "buy now", "view cart",
                "free shipping", "shipping & handling", "order now", "item added to cart",
                "proceed to checkout", "product sku", "in stock"
            ]

            services_keywords = [
                "consulting", "services", "solutions", "case studies", "clients",
                "our work", "portfolio", "agency", "digital transformation", "advisory",
                "engineering services", "development services", "bespoke", "our team",
                "client reviews", "industries we serve", "hire us", "what we do", "capabilities"
            ]

            saas_keywords = [
                "saas", "dashboard", "api", "free trial", "software platform",
                "cloud platform", "developer documentation", "integrations", "book a demo",
                "get started for free", "monthly billing", "annual plan"
            ]

            if any(k in all_texts for k in services_keywords):
                intent = "agency"
                model = "Professional Services & Strategic Solutions"
                industry = "Technology, Consulting & Professional Digital Services"
            elif any(k in all_texts for k in saas_keywords):
                intent = "saas"
                model = "B2B SaaS / Enterprise Software Platform"
                industry = "Software, Cloud & Enterprise Technology"
            elif any(k in all_texts for k in ecommerce_transactional_keywords):
                intent = "ecommerce"
                model = "Direct-to-Consumer / Online Commerce"
                industry = "Commercial Retail & E-Commerce"
            else:
                intent = "unknown"
                model = "Unknown Business Model"
                industry = "Unknown Industry"

            # Dynamic Niche Determination
            if any(k in all_texts for k in ["cloud", "devops", "aws", "azure", "infrastructure", "kubernetes", "sre"]):
                niche = "Cloud Architecture & Infrastructure Engineering"
            elif any(k in all_texts for k in ["software", "development", "engineering", "applications", "full stack", "web development"]):
                niche = "Digital Engineering & Enterprise Software Solutions"
            elif any(k in all_texts for k in ["ai", "machine learning", "artificial intelligence", "data", "analytics", "llm"]):
                niche = "AI, Data & Intelligent Systems Consulting"
            elif any(k in all_texts for k in ["design", "ux", "ui", "creative", "branding", "user experience"]):
                niche = "Experience Design & Digital Transformation"
            elif any(k in all_texts for k in ["marketing", "seo", "growth", "advertising", "content"]):
                niche = "Digital Growth & Performance Marketing"
            elif intent == "agency":
                niche = "Enterprise Digital Solutions & Technical Consulting"
            elif intent == "saas":
                niche = "Enterprise Cloud & Software Platform"
            elif intent == "ecommerce":
                niche = "Online Retail & Consumer Goods"
            else:
                niche = "Unknown Niche"

        # 5. Dynamic Value Proposition Grounding
        if meta_desc:
            val_prop = meta_desc
        elif h1s:
            val_prop = h1s[0]
            if h2s and len(val_prop) < 45:
                val_prop = f"{val_prop} - {h2s[0]}"
        else:
            val_prop = None

        audience = None

        # 7. Dynamic Extraction of Real Services/Offerings
        generic_headers = {
            "about us", "about", "contact us", "contact", "privacy policy", "terms of service", 
            "terms and conditions", "terms", "cookie policy", "privacy", "home", "navigation", 
            "menu", "footer", "header", "get in touch", "our blog", "blog", "recent posts", 
            "news", "faqs", "faq", "overview", "quick links", "follow us", "social", "careers",
            "subscribe", "newsletter", "copyright", "testimonials", "case studies"
        }
        extracted_services: List[str] = []
        for h in h2s + h3s:
            cleaned = h.strip()
            if 4 < len(cleaned) <= 60 and cleaned.lower() not in generic_headers and not cleaned.lower().startswith("copyright"):
                if cleaned not in extracted_services:
                    extracted_services.append(cleaned)
            if len(extracted_services) >= 5:
                break

        if not extracted_services:
            extracted_services = []

        # 8. Dynamic Primary CTA
        primary_cta = self._extract_primary_cta(evidence_list, intent)

        # ----------------------------------------------------------------------
        # Capability Handlers
        # ----------------------------------------------------------------------
        if capability in ["business_intelligence", "semantic_extraction"]:
            return {
                "business_name": biz_name,
                "industry": industry,
                "niche": niche,
                "products": extracted_services[:3],
                "services": extracted_services,
                "target_audience": audience,
                "business_model": model,
                "value_proposition": val_prop,
                "primary_intent": intent,
                "primary_cta": primary_cta,
                "confidence": None,
                "evidence_status": "inferred_from_fallback",
                "claims": []
            }

        elif capability == "business_extract":
            return {
                "business_name": biz_name,
                "industry": industry,
                "niche": niche,
                "stated_audience_phrases": [audience] if audience else [],
                "stated_offer": val_prop,
                "primary_cta": primary_cta,
                "secondary_cta": None,
                "pricing_visible": "pricing" in all_texts,
                "motion_signals": "sales_assisted" if intent == "agency" else ("self_serve" if intent in ["saas", "ecommerce"] else "hybrid"),
                "evidence_refs": [ev.id for ev in evidence_list[:3]]
            }

        elif capability == "business_position":
            return {
                "economic_buyer_title": None,
                "target_org_scale": None,
                "operational_pain_points": [],
                "defensible_moat_type": "unknown",
                "business_model": model,
                "monetization_motion": "sales_assisted" if intent == "agency" else ("self_serve" if intent in ["saas", "ecommerce"] else "hybrid"),
                "value_proposition": val_prop,
                "five_second_clarity": {
                    "band": "adequate" if val_prop else "unmeasured",
                    "evidence_status": "inferred_fallback",
                    "evidence_refs": [ev.id for ev in evidence_list[:2]],
                    "rationale": f"Brand identity ({biz_name}) from crawl." if val_prop else "No value proposition extracted."
                },
                "cac_impact": {
                    "band": "unmeasured",
                    "mechanism": None,
                    "numeric_estimate": None
                },
                "claims": []
            }

        elif capability == "business_discovery":
            return {
                "business_name": biz_name,
                "industry": industry,
                "sub_industry": niche,
                "what_company_does": val_prop,
                "who_it_serves": [audience] if audience else [],
                "what_it_sells": extracted_services,
                "how_it_makes_money": f"Heuristic motion: {model}." if model != "Unknown Business Model" else None,
                "core_problem_solved": None,
                "primary_business_objective": "Lead Generation" if intent == "agency" else ("Commercial Conversions" if intent in ["saas", "ecommerce"] else "Unmeasured"),
                "confidence": None,
                "evidence_excerpts": [h for h in all_texts.splitlines() if len(h.strip()) > 20][:3] or [val_prop]
            }


        elif capability == "intent_journey":
            return {
                "primary_intent": intent,
                "secondary_intents": [],
                "journey_stages": ["Discovery", "Solution Evaluation", "Trust Verification", "Proposal Request"] if intent == "agency" else ["Discovery", "Education", "Evaluation", "Conversion"],
                "conversion_events": [primary_cta] if primary_cta else [],
                "entry_points": ["Homepage"],
                "decision_points": [],
                "exit_points": [],
                "friction_points": [] if primary_cta else ["No CTA detected in the crawl."],
                "missing_stages": [],
                "confidence": None,
                "evidence_excerpts": [primary_cta] if primary_cta else []
            }

        elif capability == "category_product":
            return {
                "product_categories": [],
                "subcategories": [],
                "services": extracted_services,
                "service_categories": [niche] if niche != "Unknown Niche" else [],
                "product_families": [],
                "use_cases": [],
                "audience_segments": [audience] if audience else [],
                "confidence": None,
                "evidence_excerpts": extracted_services[:3]
            }

        elif capability == "business_model":
            return {
                "primary_model": model,
                "secondary_model": None,
                "commercial_motion": "sales_assisted" if intent == "agency" else ("self_serve" if intent in ["saas", "ecommerce"] else "unknown"),
                "conversion_model": "Direct Inquiries" if intent == "agency" else ("Online Subscription" if intent in ["saas", "ecommerce"] else "Unmeasured"),
                "confidence": None,
                "reasoning": f"Observed calls-to-action: '{primary_cta}'." if primary_cta else "No CTA observed.",
                "evidence_excerpts": [primary_cta] if primary_cta else []
            }

        elif capability == "semantic_strategist":
            return {
                "intent_alignment_analysis": (
                    f"Observed CTA: {primary_cta}." if primary_cta
                    else "No CTA observed. Alignment unknown."
                ),
                "architecture_supports_goal": False,
                "value_proposition_clarity": "unknown_without_model",
                "machine_comprehension_assessment": "unmeasured",
                "contradictions_detected": [],
                "content_gaps": [],
                "strategic_hypotheses": [],
                "confidence": None,
                "evidence_excerpts": [val_prop] if val_prop else []
            }

        elif capability == "geo_analysis":
            return {
                "extractability_score": None,
                "information_gain_score": None,
                "citation_readiness_score": None,
                "entity_clarity_score": None,
                "claims": [],
                "status": "UNAVAILABLE",
                "notes": "Generative Engine Optimization semantic analysis requires an active LLM inference model. Deterministic schema and markup checks run in deterministic analyzers."
            }


        elif capability == "ai_search_simulation":
            return {
                "ai_search_matrix": [],
                "evaluations": [],
                "claims": [],
                "status": "UNAVAILABLE",
                "notes": "AI search query simulation is unavailable when inference models are offline. Scores kept null.",
            }

        elif capability in ["content_analysis", "content_intelligence", "ux_conversion"]:
            return {
                "status": "UNAVAILABLE",
                "unavailable_reason": "no_llm",
                "claims": [],
                "notes": "Copy and UX diagnosis requires a live model. Deterministic SEO/UX scores still run in page_intelligence.",
            }

        elif capability == "critic":
            return {
                "verified_claims_count": len(evidence_list),
                "critic_verdict": "Deterministic fallback checks only; semantic entailment unmeasured.",
                "hallucination_rate": None,
                "status": "UNAVAILABLE"
            }

        elif capability in ["synthesizer", "strategist"]:
            observed = []
            if biz_name and biz_name != "Unknown Brand":
                observed.append(f"Brand from crawl: {biz_name}.")
            if h1s:
                observed.append(f"H1: {h1s[0]}.")
            if primary_cta:
                observed.append(f"CTA: {primary_cta}.")
            story = " ".join(observed) if observed else "LLM unavailable. No executive story was invented."
            return {
                "status": "UNAVAILABLE",
                "story_summary": story + " Full C-suite diagnostic requires a live model.",
                "what_site_gets_right": observed[:3],
                "what_is_holding_it_back": ["Model offline — strategic claims not generated."],
                "primary_strategic_opportunity": "Re-run the audit with an LLM key. Do not act on canned GEO advice.",
                "consultant_advice_what_to_ignore": "Ignore any leftover template GEO/schema essay from a previous run.",
                "three_way_comparison": {
                    "human_visitor_perspective": "unmeasured",
                    "search_engine_perspective": "unmeasured",
                    "ai_answer_engine_perspective": "unmeasured",
                },
                "roadmap_7_days": [],
                "roadmap_30_days": [],
                "roadmap_90_days": [],
            }

        return {"status": "completed", "claims": []}


