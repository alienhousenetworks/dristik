"""Tamper-evident, freshness-aware evidence ledger (Phase 3, blueprint §2.2).

Each ledger entry gets ``entry_sha256``, a hash over its JSON-normalised content excluding
the seal itself. The whole ledger gets a root hash over the sorted entry hashes. JSON
normalisation (sort_keys, default=str) is stable across persistence round-trips, so a
reloaded report verifies byte-for-byte. Any edit to an entry after sealing, or any
added/removed entry, is detectable.

Freshness: evidence older than ``max_age_days`` (from ``captured_at``) is STALE and must be
re-collected before a finding based on it is described as current.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

SEAL_FIELD = "entry_sha256"
DEFAULT_MAX_AGE_DAYS = 30


def _canonical(entry: Dict[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != SEAL_FIELD}
    # Round-trip through JSON first so the hash matches what a reloaded report contains.
    normalised = json.loads(json.dumps(body, sort_keys=True, default=str))
    return json.dumps(normalised, sort_keys=True, separators=(",", ":"))


def entry_hash(entry: Dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(entry).encode("utf-8")).hexdigest()


def seal_ledger(ledger: Dict[str, Dict[str, Any]]) -> str:
    """Add ``entry_sha256`` to every entry in place and return the ledger root hash."""
    for entry in ledger.values():
        entry[SEAL_FIELD] = entry_hash(entry)
    return ledger_root(ledger)


def seal_new_entries(ledger: Dict[str, Dict[str, Any]]) -> str:
    """Seal entries added after the first seal (e.g. finding evidence merged later) and return
    the new root. Entries that already carry a seal keep it, so an edit to them still shows up
    as tampered."""
    for entry in ledger.values():
        if isinstance(entry, dict) and not entry.get(SEAL_FIELD):
            entry[SEAL_FIELD] = entry_hash(entry)
    return ledger_root(ledger)


def ledger_root(ledger: Dict[str, Dict[str, Any]]) -> str:
    leaves = "\n".join(f"{k}:{(ledger[k] or {}).get(SEAL_FIELD, '')}" for k in sorted(ledger))
    return hashlib.sha256(leaves.encode("utf-8")).hexdigest()


@dataclass
class LedgerVerification:
    entries: int
    root_matches: Optional[bool]          # None when no expected root was supplied
    tampered: List[str] = field(default_factory=list)
    unsealed: List[str] = field(default_factory=list)
    stale: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.tampered and self.root_matches is not False


def _parse(ts: Any) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def verify_ledger(
    ledger: Dict[str, Dict[str, Any]],
    expected_root: Optional[str] = None,
    *,
    now: Optional[datetime] = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> LedgerVerification:
    now = now or datetime.now(timezone.utc)
    res = LedgerVerification(entries=len(ledger), root_matches=None)
    for eid, entry in (ledger or {}).items():
        entry = entry if isinstance(entry, dict) else {}
        sealed = entry.get(SEAL_FIELD)
        if not sealed:
            res.unsealed.append(eid)
        elif sealed != entry_hash(entry):
            res.tampered.append(eid)
        captured = _parse(entry.get("captured_at") or entry.get("fetched_at"))
        if captured and now - captured > timedelta(days=max_age_days):
            res.stale.append(eid)
    if expected_root:
        res.root_matches = ledger_root(ledger) == expected_root
    return res
