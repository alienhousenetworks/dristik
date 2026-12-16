"""CRO fixes are built from the page's own markup and copy, never one paragraph for every page."""
from types import SimpleNamespace

from app.domain.enums import Category, PatchRiskLevel, Severity
from app.domain.models import Finding, FindingEvidence, PageEvidence
from app.remediation import cro_copy
from app.remediation.patch_engine import UniversalPatchEngine

HTML = """<html><body class="home">
<header><nav><a href="/">Home</a></nav></header>
<main>
<h1>Commercial roof repair in Leeds</h1>
<p>We repair flat and pitched commercial roofs across West Yorkshire with a same-week inspection.</p>
<a class="btn" href="/pricing">Learn more</a>
<a class="btn" href="/get-a-quote">Get a quote</a>
<form action="/contact" method="post">
  <input name="email" placeholder="Your email">
  <input type="text" name="phone">
  <textarea name="message" id="msg"></textarea>
  <button type="submit">Submit</button>
</form>
</main></body></html>"""

TEXT = ("We repair flat and pitched commercial roofs across West Yorkshire with a same-week inspection. "
        "Every repair carries a 10-year workmanship guarantee on labour and materials.")


def _page(url="https://roofs.example/", html=HTML, text=TEXT):
    return PageEvidence(url=url, title="Roof repair | Roofs", h1=["Commercial roof repair in Leeds"],
                        raw_html=html, text_content=text)


def _finding(title, rule_id="", desc="", url="https://roofs.example/"):
    return Finding(finding_id=rule_id or title[:10], title=title, description=desc or title, category=Category.UX_CONVERSION,
                   severity=Severity.MEDIUM, recommendation="Fix it.", rule_id=rule_id,
                   evidence=[FindingEvidence(url=url, snippet="x")])


def test_vague_cta_is_renamed_from_its_destination_with_exact_source():
    fix = cro_copy.build(_finding("Vague CTA label 'Learn more'"), _page(), [_page()])
    assert fix["block"] is None
    assert fix["before"] == '<a class="btn" href="/pricing">Learn more</a>'
    assert fix["after"] == '<a class="btn" href="/pricing">See pricing</a>'
    labels = {c["new_label"] for c in fix["metadata"]["changes"]}
    assert "Send message" in labels  # the form's Submit button, named from its fields


def test_form_fields_get_autocomplete_type_and_names():
    fix = cro_copy.build(_finding("Inputs lack labels", rule_id="cro_form_semantics"), _page(), [_page()])
    changes = {c["field"]: c for c in fix["metadata"]["changes"]}
    assert 'autocomplete="email"' in changes["email"]["after"] and 'type="email"' in changes["email"]["after"]
    assert 'type="tel"' in changes["phone"]["after"]
    assert 'aria-label="Your email"' in changes["email"]["after"]
    assert all(c["before"] in HTML for c in changes.values())


def test_trust_quotes_site_proof_beside_the_cta_and_refuses_to_invent():
    fix = cro_copy.build(_finding("Missing trust signals near the CTA"), _page(), [_page()])
    assert "10-year workmanship guarantee" in fix["after"]
    assert fix["before"] in HTML and fix["after"].startswith(fix["before"])
    bare = _page(text="We repair roofs in Leeds and the surrounding area for businesses.")
    blocked = cro_copy.build(_finding("Missing trust signals near the CTA"), bare, [bare])
    assert blocked["block"] and "will not invent" in blocked["block"]


def test_behaviour_defects_become_developer_tasks_not_copy():
    fix = cro_copy.build(_finding("Conversion button does nothing", rule_id="cro_dead_cta"), _page(), [_page()])
    assert fix["risk"] == "DEVELOPER_REQUIRED" and fix["block"] and fix["after"] == ""


def test_skip_link_goes_first_in_body_and_ids_main():
    fix = cro_copy.build(_finding("No working skip link", rule_id="cro_no_skip_link"), _page(), [_page()])
    assert fix["before"] == '<body class="home">' and 'href="#main"' in fix["after"]
    assert any(c["after"] == '<main id="main">' for c in fix["metadata"]["changes"])


def test_engine_emits_one_applicable_patch_per_change_and_no_generic_paragraph():
    engine = UniversalPatchEngine()
    profile = SimpleNamespace(business_name="Roofs", niche="roofing", value_proposition="Same-week commercial roof repair.")
    patches = engine.generate_patches(
        [_finding("Vague CTA label", rule_id=""), _finding("Inputs lack labels", rule_id="cro_form_semantics")],
        business_profile=profile, website_url="https://roofs.example/", pages=[_page()],
    )
    copy = [p for p in patches if p.category == Category.UX_CONVERSION]
    assert not any('class="value-prop"' in (p.after_snippet or "") for p in copy)
    applicable = [p for p in copy if not p.is_blocked and p.before_snippet]
    assert all(p.before_snippet in HTML for p in applicable)
    assert len({p.before_snippet for p in applicable}) == len(applicable)
    assert any(p.risk_level == PatchRiskLevel.SAFE_AUTO for p in applicable)
    hero = next(p for p in patches if p.finding_id == "F-COPY-HERO")
    assert hero.before_snippet == "<h1>Commercial roof repair in Leeds</h1>"
    assert "Same-week commercial roof repair." in hero.after_snippet
