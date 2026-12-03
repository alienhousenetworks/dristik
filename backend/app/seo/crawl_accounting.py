"""Crawl accounting (blueprint §3.5: "all discovered URLs are classified; no unexplained omissions").

Every discovered URL must land in exactly one bucket:
  analyzed  fetched and inspected
  excluded  deliberately skipped, with a reason (exclusion_breakdown)
  failed    fetch attempted and failed
  deferred  eligible but beyond the sample budget (untested)
Anything left over is unexplained and is disclosed, never hidden.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


def _g(o: Any, k: str, d: Any = None) -> Any:
    if o is None:
        return d
    if isinstance(o, dict):
        return o.get(k, d)
    return getattr(o, k, d)


@dataclass
class CrawlAccounting:
    discovered: int
    analyzed: int
    excluded: int
    failed: int
    deferred: int
    exclusion_reasons: Dict[str, int] = field(default_factory=dict)
    problems: List[str] = field(default_factory=list)

    @property
    def unexplained(self) -> int:
        return max(0, self.discovered - (self.analyzed + self.excluded + self.failed + self.deferred))

    @property
    def balanced(self) -> bool:
        return not self.problems

    def summary(self) -> str:
        return (f"{self.discovered} discovered = {self.analyzed} analysed + {self.excluded} excluded + "
                f"{self.failed} failed + {self.deferred} deferred by sample budget"
                + (f" + {self.unexplained} UNEXPLAINED" if self.unexplained else ""))


def account_crawl(manifest: Any) -> CrawlAccounting:
    inv = _g(manifest, "crawl_inventory") or {}
    pages = list(_g(manifest, "pages") or [])
    discovered = int(_g(inv, "discovered_total", 0) or _g(manifest, "total_pages_discovered", 0) or len(pages))
    analyzed = int(_g(inv, "analyzed_total", 0) or len(pages))
    excluded = int(_g(inv, "excluded_total", 0) or 0)
    failed = int(_g(inv, "failed_total", 0) or 0)
    deferred = int(_g(inv, "untested_total", 0) or len(_g(manifest, "untested_discovered_urls") or []))
    reasons = {str(k): int(v or 0) for k, v in (_g(manifest, "exclusion_breakdown") or {}).items()}
    acc = CrawlAccounting(discovered, analyzed, excluded, failed, deferred, reasons)
    if acc.unexplained:
        acc.problems.append(f"{acc.unexplained} discovered URL(s) are neither analysed, excluded, failed nor deferred.")
    if excluded and sum(reasons.values()) < excluded:
        acc.problems.append(f"{excluded - sum(reasons.values())} excluded URL(s) have no recorded exclusion reason.")
    return acc
