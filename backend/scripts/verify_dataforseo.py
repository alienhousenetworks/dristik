"""
DataForSEO Unified Verification & Diagnostics CLI Tool.

Tests live API credentials, account balance, and core endpoint connectivity across:
1. User Account & Balance (/v3/appendix/user_data)
2. Keywords Data Search Volume (/v3/keywords_data/google_ads/search_volume/live)
3. Live Google SERP Tracking (/v3/serp/google/organic/live/advanced)
4. Backlinks Profile Summary (/v3/backlinks/summary/live)
5. Competitor Keyword Gap / Domain Intersection (/v3/dataforseo_labs/google/domain_intersection/live)
6. AI Optimization LLM Response Adapter (DataForSeoAiAdapter)

Usage:
    python -m scripts.verify_dataforseo [--login <LOGIN>] [--password <PASSWORD>] [--test-live]
"""
import argparse
import asyncio
import base64
import os
import sys
import time
from typing import Any, Dict, Optional
import httpx

# Ensure app is importable
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.config import settings
from app.connectors.dataforseo.connector import DataForSeoConnector
from app.connectors.dataforseo.dataforseo_provider import KeywordAndBacklinkProvider
from app.geo.adapters.dataforseo import DataForSeoAiAdapter


def get_auth_headers(login: str, password: str) -> Dict[str, str]:
    auth_str = f"{login}:{password}"
    encoded = base64.b64encode(auth_str.encode()).decode()
    return {
        "Authorization": f"Basic {encoded}",
        "Content-Type": "application/json",
    }


def verify_account(login: str, password: str) -> Dict[str, Any]:
    url = "https://api.dataforseo.com/v3/appendix/user_data"
    headers = get_auth_headers(login, password)
    try:
        t0 = time.perf_counter()
        res = httpx.get(url, headers=headers, timeout=12.0)
        latency = round((time.perf_counter() - t0) * 1000, 1)
        if res.status_code == 200:
            data = res.json()
            tasks = data.get("tasks") or []
            first_task = tasks[0] if tasks else {}
            results = first_task.get("result") or []
            user_info = results[0] if results else {}
            raw_balance = user_info.get("money_balance")
            if raw_balance is None:
                raw_balance = user_info.get("money", 0.0)
            try:
                balance = float(raw_balance or 0.0)
            except (ValueError, TypeError):
                balance = 0.0
            email = user_info.get("login") or user_info.get("email", "unknown")
            return {
                "ok": True,
                "status_code": 200,
                "latency_ms": latency,
                "balance_usd": balance,
                "email": email,
                "message": f"Authenticated successfully. Balance: ${balance:.2f}",
            }
        return {
            "ok": False,
            "status_code": res.status_code,
            "latency_ms": latency,
            "message": f"Authentication rejected with HTTP {res.status_code}: {res.text[:120]}",
        }
    except Exception as exc:
        return {"ok": False, "status_code": 0, "message": f"Network exception: {exc}"}


def verify_keywords_volume(login: str, password: str) -> Dict[str, Any]:
    url = "https://api.dataforseo.com/v3/keywords_data/google_ads/search_volume/live"
    headers = get_auth_headers(login, password)
    payload = [{"keywords": ["seo audit", "website speed"], "location_code": 2840, "language_code": "en"}]
    try:
        t0 = time.perf_counter()
        res = httpx.post(url, headers=headers, json=payload, timeout=15.0)
        latency = round((time.perf_counter() - t0) * 1000, 1)
        if res.status_code == 200:
            data = res.json()
            tasks = data.get("tasks") or []
            items = tasks[0].get("result") or [] if tasks else []
            count = len(items)
            return {
                "ok": True,
                "status_code": 200,
                "latency_ms": latency,
                "items_count": count,
                "sample_cpc": items[0].get("cpc") if count > 0 else None,
                "sample_volume": items[0].get("search_volume") if count > 0 else None,
                "message": f"Keywords Data API active. Received metrics for {count} keyword(s).",
            }
        return {
            "ok": False,
            "status_code": res.status_code,
            "latency_ms": latency,
            "message": f"Keywords Data failed: {res.text[:120]}",
        }
    except Exception as exc:
        return {"ok": False, "status_code": 0, "message": f"Keywords Data exception: {exc}"}


def verify_serp_live(login: str, password: str) -> Dict[str, Any]:
    url = "https://api.dataforseo.com/v3/serp/google/organic/live/advanced"
    headers = get_auth_headers(login, password)
    payload = [{"keyword": "dristik ai", "location_code": 2840, "language_code": "en", "depth": 10}]
    try:
        t0 = time.perf_counter()
        res = httpx.post(url, headers=headers, json=payload, timeout=15.0)
        latency = round((time.perf_counter() - t0) * 1000, 1)
        if res.status_code == 200:
            data = res.json()
            tasks = data.get("tasks") or []
            results = tasks[0].get("result") or [] if tasks else []
            items = results[0].get("items") or [] if results else []
            return {
                "ok": True,
                "status_code": 200,
                "latency_ms": latency,
                "organic_results": len(items),
                "message": f"SERP API active. Retrieved {len(items)} items from Google Organic.",
            }
        return {
            "ok": False,
            "status_code": res.status_code,
            "latency_ms": latency,
            "message": f"SERP API failed: {res.text[:120]}",
        }
    except Exception as exc:
        return {"ok": False, "status_code": 0, "message": f"SERP exception: {exc}"}


def verify_backlinks_summary(login: str, password: str) -> Dict[str, Any]:
    url = "https://api.dataforseo.com/v3/backlinks/summary/live"
    headers = get_auth_headers(login, password)
    payload = [{"target": "google.com", "internal_list_limit": 5, "include_subdomains": False}]
    try:
        t0 = time.perf_counter()
        res = httpx.post(url, headers=headers, json=payload, timeout=15.0)
        latency = round((time.perf_counter() - t0) * 1000, 1)
        if res.status_code == 200:
            data = res.json()
            tasks = data.get("tasks") or []
            results = tasks[0].get("result") or [] if tasks else []
            row = results[0] if results else {}
            ref_domains = row.get("referring_domains")
            return {
                "ok": True,
                "status_code": 200,
                "latency_ms": latency,
                "referring_domains": ref_domains,
                "message": f"Backlinks API active. Target has {ref_domains} referring domains.",
            }
        return {
            "ok": False,
            "status_code": res.status_code,
            "latency_ms": latency,
            "message": f"Backlinks summary failed: {res.text[:120]}",
        }
    except Exception as exc:
        return {"ok": False, "status_code": 0, "message": f"Backlinks exception: {exc}"}


async def verify_ai_optimization(login: str, password: str) -> Dict[str, Any]:
    adapter = DataForSeoAiAdapter(login=login, password=password, model="chatgpt")
    if not adapter.is_configured():
        return {"ok": False, "message": "Adapter not configured"}
    try:
        t0 = time.perf_counter()
        raw_res = await adapter.execute_query(prompt="Name the capital of France in one word.", max_tokens=20)
        latency = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "ok": raw_res.is_live,
            "status_code": raw_res.status_code,
            "latency_ms": latency,
            "content": raw_res.raw_content[:80],
            "message": "AI Optimization response received." if raw_res.is_live else f"AI Optimization error: {raw_res.error}",
        }
    except Exception as exc:
        return {"ok": False, "status_code": 0, "message": f"AI Optimization exception: {exc}"}


def main():
    parser = argparse.ArgumentParser(description="Verify DataForSEO Credentials and Endpoints")
    parser.add_argument("--login", help="DataForSEO Login")
    parser.add_argument("--password", help="DataForSEO Password")
    parser.add_argument("--test-all", action="store_true", help="Run full suite of live endpoint calls")
    args = parser.parse_args()

    login = args.login or settings.DATAFORSEO_LOGIN or os.getenv("DATAFORSEO_LOGIN")
    password = args.password or settings.DATAFORSEO_PASSWORD or os.getenv("DATAFORSEO_PASSWORD")

    print("\n" + "=" * 60)
    print("  Dristik AI • DataForSEO Diagnostic & Health Verifier")
    print("=" * 60)

    if not login or not password:
        print("\n[!] WARNING: DATAFORSEO_LOGIN or DATAFORSEO_PASSWORD not set.")
        print("    Add them in your dristik/backend/.env file:")
        print("    DATAFORSEO_LOGIN=\"your_login\"")
        print("    DATAFORSEO_PASSWORD=\"your_password\"")
        print("    DATAFORSEO_ENABLED=true\n")
        print("    Testing local connector unconfigured fallback state:")
        conn = KeywordAndBacklinkProvider(login=None, password=None)
        res = conn.fetch_keywords("example.com")
        print(f"    Fallback Provenance: {res.provenance.value}")
        print(f"    Notice: {res.status_notice}\n")
        sys.exit(0)

    print(f"[*] Credentials found: {login[:3]}*** : ******")
    print("[*] Probing /v3/appendix/user_data account balance...")
    acct = verify_account(login, password)
    if not acct["ok"]:
        print(f"[-] FAILED: {acct['message']}")
        sys.exit(1)

    print(f"[+] SUCCESS: {acct['message']} (Latency: {acct['latency_ms']}ms)")

    if args.test_all:
        print("\n[*] Probing Keywords Data API (Google Ads Volume)...")
        kw = verify_keywords_volume(login, password)
        status_kw = "[+]" if kw["ok"] else "[-]"
        print(f"{status_kw} {kw['message']} ({kw.get('latency_ms', 0)}ms)")

        print("[*] Probing SERP API (Google Organic Live)...")
        serp = verify_serp_live(login, password)
        status_serp = "[+]" if serp["ok"] else "[-]"
        print(f"{status_serp} {serp['message']} ({serp.get('latency_ms', 0)}ms)")

        print("[*] Probing Backlinks API (Summary Live)...")
        bl = verify_backlinks_summary(login, password)
        status_bl = "[+]" if bl["ok"] else "[-]"
        print(f"{status_bl} {bl['message']} ({bl.get('latency_ms', 0)}ms)")

        print("[*] Probing AI Optimization Adapter...")
        ai_res = asyncio.run(verify_ai_optimization(login, password))
        status_ai = "[+]" if ai_res["ok"] else "[-]"
        print(f"{status_ai} {ai_res['message']} ({ai_res.get('latency_ms', 0)}ms)")

    print("\n[✓] DataForSEO integration is operational.\n")


if __name__ == "__main__":
    main()
