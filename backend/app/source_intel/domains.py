"""Curated domain knowledge for source categorisation (deterministic steps 4-5 of the workflow).

The lists name well-known publishers and platforms only. Anything not listed is decided from page
metadata/content, then (optionally) AI, and otherwise stays OTHER / UNKNOWN; nothing is guessed
from a domain name alone beyond the explicit patterns below.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

EDITORIAL_DOMAINS = frozenset({
    # general & business news
    "nytimes.com", "washingtonpost.com", "wsj.com", "ft.com", "bloomberg.com", "reuters.com", "apnews.com",
    "bbc.com", "bbc.co.uk", "cnn.com", "cnbc.com", "theguardian.com", "economist.com", "forbes.com",
    "businessinsider.com", "fortune.com", "time.com", "usatoday.com", "latimes.com", "npr.org", "axios.com",
    "politico.com", "theatlantic.com", "newyorker.com", "independent.co.uk", "telegraph.co.uk", "thetimes.co.uk",
    "economictimes.indiatimes.com", "indiatimes.com", "thehindu.com", "hindustantimes.com", "livemint.com",
    "ndtv.com", "moneycontrol.com", "business-standard.com", "yourstory.com", "inc42.com", "scmp.com",
    "smh.com.au", "abc.net.au", "theglobeandmail.com", "lemonde.fr", "spiegel.de", "handelsblatt.com",
    "nikkei.com", "marketwatch.com", "barrons.com", "investopedia.com", "fastcompany.com", "inc.com",
    "entrepreneur.com", "hbr.org", "mckinsey.com", "vox.com", "vice.com", "huffpost.com", "nbcnews.com",
    "abcnews.go.com", "cbsnews.com", "foxnews.com", "yahoo.com", "news.yahoo.com", "finance.yahoo.com",
    "msn.com",
    # technology & trade media
    "techcrunch.com", "venturebeat.com", "wired.com", "arstechnica.com", "theverge.com", "zdnet.com",
    "cnet.com", "engadget.com", "techradar.com", "tomsguide.com", "tomshardware.com", "pcmag.com",
    "infoworld.com", "computerworld.com", "thenewstack.io", "theregister.com", "protocol.com", "mashable.com",
    "gizmodo.com", "digitaltrends.com", "macrumors.com", "9to5mac.com", "9to5google.com", "androidauthority.com",
    "searchengineland.com", "searchenginejournal.com", "marketingland.com", "adweek.com", "adage.com",
    "martech.org", "hubspot.com/blog", "techtarget.com", "siliconangle.com", "sifted.eu", "techinasia.com",
    "geekwire.com", "fiercehealthcare.com", "healthline.com", "webmd.com", "medicalnewstoday.com",
    "nerdwallet.com", "bankrate.com", "thepointsguy.com", "wirecutter.com", "consumerreports.org",
    "goodhousekeeping.com", "vogue.com", "elle.com", "eater.com", "bonappetit.com", "lonelyplanet.com",
    "cntraveler.com", "travelandleisure.com",
})

UGC_DOMAINS = frozenset({
    # discussion & Q&A
    "reddit.com", "old.reddit.com", "quora.com", "news.ycombinator.com", "stackoverflow.com", "stackexchange.com",
    "superuser.com", "serverfault.com", "askubuntu.com", "discord.com", "discourse.org", "producthunt.com",
    "indiehackers.com", "dev.to", "hashnode.com", "medium.com", "substack.com", "tumblr.com", "blogspot.com",
    "wordpress.com", "facebook.com", "instagram.com", "x.com", "twitter.com", "threads.net", "linkedin.com",
    "tiktok.com", "youtube.com", "youtu.be", "pinterest.com", "vimeo.com", "twitch.tv", "slideshare.net",
    "github.com", "gitlab.com", "community.atlassian.com", "answers.microsoft.com", "tripadvisor.com",
    "yelp.com", "glassdoor.com", "indeed.com", "ambitionbox.com", "teamblind.com",
    # review platforms (user reviews)
    "g2.com", "capterra.com", "trustradius.com", "trustpilot.com", "getapp.com", "softwareadvice.com",
    "peerspot.com", "gartner.com/reviews", "sourceforge.net", "slashdot.org", "sitejabber.com", "bbb.org",
    "consumeraffairs.com", "productreview.com.au", "mouthshut.com", "justdial.com", "zomato.com",
    "booking.com", "airbnb.com", "amazon.com", "flipkart.com", "etsy.com", "ebay.com",
})

REFERENCE_DOMAINS = frozenset({
    "wikipedia.org", "wikimedia.org", "wikidata.org", "gartner.com", "forrester.com", "wiktionary.org", "britannica.com", "merriam-webster.com",
    "dictionary.com", "cambridge.org", "oxforddictionaries.com", "w3.org", "schema.org", "ietf.org",
    "rfc-editor.org", "iso.org", "nist.gov", "developer.mozilla.org", "mozilla.org", "python.org", "apache.org",
    "linuxfoundation.org", "kernel.org", "readthedocs.io", "readthedocs.org", "docs.github.com",
    "learn.microsoft.com", "docs.microsoft.com", "developers.google.com", "cloud.google.com", "docs.aws.amazon.com",
    "support.google.com", "support.apple.com", "developer.apple.com", "arxiv.org", "nature.com", "science.org",
    "sciencedirect.com", "springer.com", "link.springer.com", "ncbi.nlm.nih.gov", "pubmed.ncbi.nlm.nih.gov",
    "nih.gov", "who.int", "cdc.gov", "jstor.org", "scholar.google.com", "researchgate.net", "ssrn.com",
    "statista.com", "data.gov", "europa.eu", "oecd.org", "worldbank.org", "imf.org", "un.org", "investor.gov",
    "sec.gov", "irs.gov", "gov.uk", "archive.org", "openai.com/research", "crunchbase.com", "pitchbook.com",
})

# Explicit sub-domain / path patterns. Checked after the lists.
_PATTERNS: Tuple[Tuple[re.Pattern, str, str], ...] = (
    (re.compile(r"(^|\.)(gov|gouv|gob|govt|mil)(\.[a-z]{2,3})?$"), "REFERENCE", "government domain"),
    (re.compile(r"(^|\.)(edu|ac)(\.[a-z]{2,3})?$"), "REFERENCE", "academic domain"),
    (re.compile(r"^(docs|developer|developers|dev-docs|api|apidocs|wiki|kb|knowledgebase|help|support|learn)\."),
     "REFERENCE", "documentation / knowledge-base sub-domain"),
    (re.compile(r"^(forum|forums|community|communities|discuss|discussion|answers|groups)\."), "UGC",
     "community / forum sub-domain"),
    (re.compile(r"^(news|press|newsroom|magazine|mag)\.(?!.*(gov|edu))"), "EDITORIAL", "news / magazine sub-domain"),
)

CATEGORIES = ("OWNED", "COMPETITOR", "EDITORIAL", "UGC", "REFERENCE", "OTHER", "UNKNOWN")


def _in(host: str, path: str, domains: frozenset) -> Optional[str]:
    for d in domains:
        if "/" in d:
            h, p = d.split("/", 1)
            if (host == h or host.endswith("." + h)) and path.lstrip("/").startswith(p):
                return d
        elif host == d or host.endswith("." + d):
            return d
    return None


def known_category(host: str, path: str = "") -> Optional[Tuple[str, str, str]]:
    """(category, method, reason) from the curated lists and explicit patterns, or None."""
    host = (host or "").lower()
    for cat, domains in (("REFERENCE", REFERENCE_DOMAINS), ("EDITORIAL", EDITORIAL_DOMAINS), ("UGC", UGC_DOMAINS)):
        hit = _in(host, path, domains)
        if hit:
            return cat, "known_domain_list", f"{hit} is a known {cat.lower()} source"
    for pattern, cat, why in _PATTERNS:
        if pattern.search(host):
            return cat, "domain_pattern", why
    return None
