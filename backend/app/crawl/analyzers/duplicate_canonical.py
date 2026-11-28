"""
Site-Wide Duplicate Content & Canonical Resolution Engine — Enterprise Crawling
Detects exact duplicates, near-duplicates via 64-bit SimHash, and audits canonical
graphs (self, cross-domain, relative, chains, loops, broken targets, and missing pointers).
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field


class DuplicateClusterSummary(BaseModel):
    cluster_id: str
    cluster_type: str  # EXACT | NEAR_DUPLICATE
    similarity_score: float  # 0.0 to 1.0 (1.0 = identical)
    leader_url: str
    member_urls: List[str] = Field(default_factory=list)
    has_canonical_pointer: bool = False


class CanonicalConflictSummary(BaseModel):
    url: str
    canonical_target: str
    issue_type: str  # MISSING | RELATIVE | MISMATCH | CHAIN | LOOP | TARGET_NOT_FOUND | TARGET_NOINDEX | CROSS_DOMAIN
    severity: str    # CRITICAL | HIGH | MEDIUM | LOW
    recommendation: str


class DuplicateCanonicalAuditResult(BaseModel):
    exact_duplicate_clusters: List[DuplicateClusterSummary] = Field(default_factory=list)
    near_duplicate_clusters: List[DuplicateClusterSummary] = Field(default_factory=list)
    canonical_conflicts: List[CanonicalConflictSummary] = Field(default_factory=list)
    total_duplicate_urls_count: int = 0
    canonical_conflict_count: int = 0


def compute_simhash(text: str) -> int:
    """
    Computes a 64-bit SimHash over word shingles for near-duplicate text detection.
    """
    if not text:
        return 0

    tokens = re.findall(r"\b[a-zA-Z0-9]{3,}\b", text.lower())
    if not tokens:
        return 0

    # 3-word shingles
    shingles = []
    if len(tokens) >= 3:
        for i in range(len(tokens) - 2):
            shingles.append(f"{tokens[i]} {tokens[i+1]} {tokens[i+2]}")
    else:
        shingles = tokens

    v = [0] * 64
    for shingle in shingles:
        # 64-bit hash
        h = int(hashlib.md5(shingle.encode("utf-8")).hexdigest()[:16], 16)
        for i in range(64):
            bit = (h >> i) & 1
            if bit == 1:
                v[i] += 1
            else:
                v[i] -= 1

    fingerprint = 0
    for i in range(64):
        if v[i] > 0:
            fingerprint |= (1 << i)

    return fingerprint


def simhash_similarity(hash1: int, hash2: int) -> float:
    """Computes similarity (0.0 to 1.0) based on Hamming distance of two 64-bit SimHashes."""
    if hash1 == 0 and hash2 == 0:
        return 1.0
    if hash1 == 0 or hash2 == 0:
        return 0.0

    xor = hash1 ^ hash2
    hamming_distance = bin(xor).count("1")
    return round((64 - hamming_distance) / 64.0, 3)


class DuplicateCanonicalAuditor:
    """
    Evaluates site-wide crawl corpus for exact duplicates, near-duplicates,
    and canonical tag conflicts/chains/loops.
    """

    @classmethod
    def audit_pages(
        cls,
        pages: List[Any],
        base_domain: str = ""
    ) -> DuplicateCanonicalAuditResult:
        if not pages:
            return DuplicateCanonicalAuditResult()

        page_data: List[Dict[str, Any]] = []
        url_to_status: Dict[str, int] = {}
        url_to_noindex: Dict[str, bool] = {}
        url_to_canonical: Dict[str, Optional[str]] = {}

        for p in pages:
            u = getattr(p, "url", None) or (p.get("url") if isinstance(p, dict) else "")
            if not u:
                continue
            status = getattr(p, "status_code", 200) or (p.get("status_code", 200) if isinstance(p, dict) else 200)
            body = (getattr(p, "body_text", None) or getattr(p, "text", "") or (p.get("body_text", "") if isinstance(p, dict) else "")) or ""
            canon = getattr(p, "canonical_url", None) or (p.get("canonical_url") if isinstance(p, dict) else None)
            robots = (getattr(p, "robots_meta", "") or (p.get("robots_meta", "") if isinstance(p, dict) else "") or "").lower()
            x_robots = (getattr(p, "x_robots_tag", "") or (p.get("x_robots_tag", "") if isinstance(p, dict) else "") or "").lower()
            is_noindex = "noindex" in f"{robots} {x_robots}"

            norm_u = u.rstrip("/")
            url_to_status[norm_u] = status
            url_to_noindex[norm_u] = is_noindex
            url_to_canonical[norm_u] = canon.rstrip("/") if canon else None

            # Clean body text: collapse whitespace
            clean_body = re.sub(r"\s+", " ", body).strip().lower()
            body_hash = hashlib.sha256(clean_body.encode("utf-8")).hexdigest() if clean_body else ""
            sim_h = compute_simhash(clean_body) if len(clean_body) > 100 else 0

            page_data.append({
                "url": u,
                "norm_url": norm_u,
                "status": status,
                "clean_body": clean_body,
                "body_hash": body_hash,
                "simhash": sim_h,
                "canonical": canon,
                "is_noindex": is_noindex,
            })

        # -------------------------------------------------------------
        # 1. Exact Duplicate Clusters (Identical Content Hash)
        # -------------------------------------------------------------
        exact_clusters_map: Dict[str, List[str]] = {}
        for pd in page_data:
            if pd["body_hash"] and len(pd["clean_body"]) >= 150:
                exact_clusters_map.setdefault(pd["body_hash"], []).append(pd["url"])

        exact_clusters: List[DuplicateClusterSummary] = []
        exact_duplicate_urls: Set[str] = set()
        c_counter = 1

        for b_hash, urls in exact_clusters_map.items():
            if len(urls) > 1:
                # Leader is preferably the shortest URL or canonical target
                leader = sorted(urls, key=lambda x: (len(x), x))[0]
                has_canon = any(url_to_canonical.get(u.rstrip("/")) == leader.rstrip("/") for u in urls if u != leader)
                exact_clusters.append(DuplicateClusterSummary(
                    cluster_id=f"exact_dup_{c_counter:03d}",
                    cluster_type="EXACT",
                    similarity_score=1.0,
                    leader_url=leader,
                    member_urls=urls,
                    has_canonical_pointer=has_canon,
                ))
                for u in urls:
                    exact_duplicate_urls.add(u)
                c_counter += 1

        # -------------------------------------------------------------
        # 2. Near-Duplicate Clusters (SimHash Similarity >= 88%)
        # -------------------------------------------------------------
        near_clusters: List[DuplicateClusterSummary] = []
        n_counter = 1
        seen_in_near: Set[str] = set()

        for i in range(len(page_data)):
            p1 = page_data[i]
            if p1["url"] in exact_duplicate_urls or p1["url"] in seen_in_near or p1["simhash"] == 0:
                continue

            current_group = [p1["url"]]
            for j in range(i + 1, len(page_data)):
                p2 = page_data[j]
                if p2["url"] in exact_duplicate_urls or p2["url"] in seen_in_near or p2["simhash"] == 0:
                    continue
                sim = simhash_similarity(p1["simhash"], p2["simhash"])
                if sim >= 0.88:
                    current_group.append(p2["url"])

            if len(current_group) > 1:
                leader = sorted(current_group, key=lambda x: (len(x), x))[0]
                has_canon = any(url_to_canonical.get(u.rstrip("/")) == leader.rstrip("/") for u in current_group if u != leader)
                near_clusters.append(DuplicateClusterSummary(
                    cluster_id=f"near_dup_{n_counter:03d}",
                    cluster_type="NEAR_DUPLICATE",
                    similarity_score=0.90,
                    leader_url=leader,
                    member_urls=current_group,
                    has_canonical_pointer=has_canon,
                ))
                for u in current_group:
                    seen_in_near.add(u)
                n_counter += 1

        # -------------------------------------------------------------
        # 3. Canonical Graph & Conflict Analysis
        # -------------------------------------------------------------
        conflicts: List[CanonicalConflictSummary] = []

        for pd in page_data:
            u = pd["url"]
            norm_u = pd["norm_url"]
            canon = pd["canonical"]

            # Check A: Missing canonical tag
            if not canon:
                conflicts.append(CanonicalConflictSummary(
                    url=u,
                    canonical_target="",
                    issue_type="MISSING",
                    severity="HIGH" if pd["status"] == 200 and not pd["is_noindex"] else "LOW",
                    recommendation=f"Add a self-referencing rel='canonical' tag on '{u}' to prevent duplicate parameter indexing.",
                ))
                continue

            # Check B: Relative canonical tag
            if not canon.startswith(("http://", "https://")):
                conflicts.append(CanonicalConflictSummary(
                    url=u,
                    canonical_target=canon,
                    issue_type="RELATIVE",
                    severity="HIGH",
                    recommendation=f"Update relative canonical '{canon}' on '{u}' to an absolute URL with full scheme and hostname.",
                ))
                continue

            norm_canon = canon.rstrip("/")

            # Check C: Self-canonical confirmation
            if norm_canon == norm_u:
                continue

            # Check D: Cross-domain canonical
            parsed_u = urllib.parse.urlsplit(u)
            parsed_c = urllib.parse.urlsplit(canon)
            if parsed_u.netloc.lower() != parsed_c.netloc.lower():
                conflicts.append(CanonicalConflictSummary(
                    url=u,
                    canonical_target=canon,
                    issue_type="CROSS_DOMAIN",
                    severity="MEDIUM",
                    recommendation=f"Verify cross-domain canonical from '{u}' to '{canon}'. Ensure this consolidation is intentional.",
                ))

            # Check E: Canonical chains & loops
            second_hop = url_to_canonical.get(norm_canon)
            if second_hop:
                if second_hop == norm_u:
                    conflicts.append(CanonicalConflictSummary(
                        url=u,
                        canonical_target=canon,
                        issue_type="LOOP",
                        severity="CRITICAL",
                        recommendation=f"Canonical loop detected between '{u}' and '{canon}'. Point both pages to a single authoritative URL.",
                    ))
                elif second_hop != norm_canon:
                    conflicts.append(CanonicalConflictSummary(
                        url=u,
                        canonical_target=canon,
                        issue_type="CHAIN",
                        severity="HIGH",
                        recommendation=f"Canonical chain detected: '{u}' -> '{canon}' -> '{second_hop}'. Update '{u}' directly to '{second_hop}'.",
                    ))

            # Check F: Target not found or target noindexed
            target_status = url_to_status.get(norm_canon)
            if target_status is not None and target_status >= 400:
                conflicts.append(CanonicalConflictSummary(
                    url=u,
                    canonical_target=canon,
                    issue_type="TARGET_NOT_FOUND",
                    severity="CRITICAL",
                    recommendation=f"Canonical target '{canon}' returns HTTP {target_status}. Update to an active HTTP 200 page.",
                ))

            target_noindex = url_to_noindex.get(norm_canon)
            if target_noindex is True:
                conflicts.append(CanonicalConflictSummary(
                    url=u,
                    canonical_target=canon,
                    issue_type="TARGET_NOINDEX",
                    severity="CRITICAL",
                    recommendation=f"Canonical target '{canon}' declares 'noindex'. Search engines ignore canonicals pointing to noindexed pages.",
                ))

        total_dup = len(exact_duplicate_urls) + len(seen_in_near)

        return DuplicateCanonicalAuditResult(
            exact_duplicate_clusters=exact_clusters,
            near_duplicate_clusters=near_clusters,
            canonical_conflicts=conflicts,
            total_duplicate_urls_count=total_dup,
            canonical_conflict_count=len(conflicts),
        )
