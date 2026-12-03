"""Safe HSTS recommendation (blueprint SEO-02).

`includeSubDomains` makes browsers refuse plain HTTP on EVERY subdomain for max-age
seconds, so an internal tool, mail host or legacy subdomain without HTTPS becomes
unreachable. `preload` bakes this into browsers and is slow to undo. Neither may be
recommended until every subdomain is confirmed to serve valid HTTPS. Dristik does not
enumerate subdomains, so the default recommendation never includes them.
"""

HSTS_SAFE_VALUE = "max-age=31536000"
HSTS_HEADER_LINE = f"Strict-Transport-Security: {HSTS_SAFE_VALUE}"
HSTS_STAGING_NOTE = (
    "Add includeSubDomains only after confirming every subdomain serves valid HTTPS, "
    "and add preload only after that has run cleanly (preload is hard to reverse)."
)
HSTS_RECOMMENDATION = f"Serve {HSTS_HEADER_LINE} on HTTPS responses. {HSTS_STAGING_NOTE}"
