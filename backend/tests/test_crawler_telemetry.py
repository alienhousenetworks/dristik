"""AI crawler telemetry: provider parsing, IP verification, intent, secure ingestion, analytics, alerts. No network."""
from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent_pages import bots
from app.crawler_telemetry import alerts, ingest, parsers, registry, s3

GPT_IP, GOOGLE_IP, SPOOF_IP = "20.171.206.7", "66.249.66.1", "203.0.113.9"
GPT_UA = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.2; +https://openai.com/gptbot"
CHATGPT_USER = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ChatGPT-User/1.0; +https://openai.com/bot"
CLAUDE_UA = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)"
GOOGLE_UA = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
STORE_UA = "Mozilla/5.0 (X11; Linux x86_64; Storebot-Google/1.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/79.0 Safari/537.36"
HUMAN_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
RANGES = {"https://openai.com/gptbot.json": {"prefixes": [{"ipv4Prefix": "20.171.206.0/24"}]},
          registry._GOOGLE_RANGES[0]: {"prefixes": [{"ipv4Prefix": "66.249.64.0/19"}]}}


def ts(minutes_ago: float = 5) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def cf(ip, ua, path="/", status=200, ray=None, host="acmeshoes.in", t=None, action=None, cache="hit", ttfb=40, nbytes=5000, cat=None):
    o = {"ClientIP": ip, "ClientRequestHost": host, "ClientRequestMethod": "GET", "ClientRequestURI": path, "ClientRequestUserAgent": ua,
         "EdgeResponseStatus": status, "EdgeResponseBytes": nbytes, "EdgeStartTimestamp": t or ts(), "EdgeTimeToFirstByteMs": ttfb,
         "CacheCacheStatus": cache, "RayID": ray or uuid.uuid4().hex[:16], "EdgeColoCode": "BOM", "SecurityAction": action or ""}
    if cat:
        o["VerifiedBotCategory"] = cat
    return json.dumps(o)


# ------------------------------------------------------------------------------ parsers
def test_provider_parsers_normalise_each_format():
    lines = [cf(GPT_IP, GPT_UA, "/products/runner-2?color=red", 200, ray="r1", action="block"), json.dumps({"content": "test", "filename": "test.txt"}),
             "{not json", json.dumps({"ClientRequestURI": "/x"})]
    out = list(parsers.parse("cloudflare", lines))
    ok = [e for _, e, _ in out if e]
    assert len(ok) == 1 and ok[0]["path"] == "/products/runner-2" and ok[0]["query"] == "color=red" and ok[0]["waf"] is True
    assert ok[0]["request_id"] == "r1" and ok[0]["latency_ms"] == 40.0 and ok[0]["ts"].tzinfo
    assert [(n, err) for n, e, err in out if err] == [(3, "not valid JSON"), (4, "missing or unreadable timestamp")]  # test file skipped

    w3c = ["#Version: 1.0", "#Fields: date time x-edge-location sc-bytes c-ip cs-method cs(Host) cs-uri-stem sc-status cs(Referer) "
           "cs(User-Agent) cs-uri-query x-edge-result-type x-edge-request-id x-host-header time-taken",
           "\t".join(["2026-12-01", "10:00:00", "BOM50-C1", "1200", GOOGLE_IP, "GET", "d1.cloudfront.net", "/about", "404", "-",
                      "Mozilla/5.0%20(compatible;%20Googlebot/2.1;%20+http://www.google.com/bot.html)", "-", "Error", "req-9", "acmeshoes.in", "0.123"])]
    e = next(e for _, e, _ in parsers.parse("cloudfront", w3c) if e)
    assert e["ua"].startswith("Mozilla/5.0 (compatible; Googlebot") and e["host"] == "acmeshoes.in" and e["latency_ms"] == 123.0
    assert e["status"] == 404 and e["waf"] is None and e["cache"] == "Error" and e["ts"].isoformat().startswith("2026-12-01T10:00:00")

    fields = ["timestamp", "c-ip", "sc-status", "sc-bytes", "cs-method", "x-host-header", "cs-uri-stem", "cs-user-agent", "x-edge-request-id"]
    rt = list(parsers.parse("cloudfront_realtime", ["\t".join(["1764583200.250", GPT_IP, "200", "900", "GET", "acmeshoes.in", "/", "GPTBot/1.2", "rt1"]),
                                                    "too\tfew"], {"fields": fields}))
    assert rt[0][1]["ts"].microsecond == 250000 and rt[0][1]["request_id"] == "rt1" and "expected 9 fields" in rt[1][2]

    fe = next(e for _, e, _ in parsers.parse("fastly", [json.dumps({"timestamp": "2026-12-01T10:00:00+0000", "client_ip": GPT_IP, "host": "acmeshoes.in",
                                                                    "method": "GET", "url": "/a?b=1", "status": 503, "bytes": 10, "user_agent": GPT_UA,
                                                                    "duration_ms": 900, "cache_status": "MISS", "request_id": "x1", "pop": "BOM"})]) if e)
    assert fe["status"] == 503 and fe["query"] == "b=1" and fe["waf"] is None

    body = json.dumps([{"id": "1", "source": "build", "message": "compiled"},
                       {"id": "2", "requestId": "vr1", "source": "edge", "timestamp": 1764583200000,
                        "proxy": {"timestamp": 1764583200000, "method": "GET", "host": "acmeshoes.in", "path": "/p/1", "userAgent": [CHATGPT_USER],
                                  "statusCode": 200, "clientIp": GPT_IP, "region": "bom1", "vercelCache": "HIT", "wafAction": "deny"}}])
    ve = [e for _, e, _ in parsers.parse("vercel", parsers.to_lines("vercel", body)) if e]
    assert len(ve) == 1 and ve[0]["request_id"] == "vr1" and ve[0]["waf"] is True and ve[0]["ua"] == CHATGPT_USER

    clf = f'{GPT_IP} - - [01/Dec/2026:10:00:00 +0000] "GET /blog/post HTTP/1.1" 200 5120 "-" "{GPT_UA}"'
    ge = list(parsers.parse("generic", [clf, "garbage line"], {"default_host": "acmeshoes.in"}))
    assert ge[0][1]["host"] == "acmeshoes.in" and ge[0][1]["bytes"] == 5120 and ge[1][2].startswith("not JSON")


# ------------------------------------------------------------------------------ verification + intent
@pytest.fixture
def net(monkeypatch):
    async def fake_json(url):
        if url in RANGES:
            return RANGES[url]
        raise httpx.HTTPError("no list in test")

    monkeypatch.setattr(bots, "_http_json", fake_json)
    monkeypatch.setattr(bots, "_ranges", {})
    monkeypatch.setattr(bots, "_dns", {})
    monkeypatch.setattr(bots, "resolver", lambda ip: (None, []))


def test_verification_states_and_intent(net):
    import asyncio

    v = asyncio.run(registry.verify_many([("GPTBot", GPT_IP), ("GPTBot", SPOOF_IP), ("ClaudeBot", "1.2.3.4"), ("GPTBot", None)]))
    custom = asyncio.run(registry.verify_many([("ClaudeBot", "5.6.7.8"), ("ClaudeBot", "1.2.3.4")], {"ClaudeBot": ["5.6.7.0/24"]}))
    assert v[("GPTBot", GPT_IP)]["status"] == "VERIFIED_IP"
    assert v[("GPTBot", SPOOF_IP)]["status"] == "UNVERIFIED_IP"
    assert v[("ClaudeBot", "1.2.3.4")]["status"] == "USER_AGENT_ONLY"  # Anthropic publishes nothing: never reported as verified
    assert v[("GPTBot", None)]["status"] == "USER_AGENT_ONLY"
    assert custom[("ClaudeBot", "5.6.7.8")]["status"] == "VERIFIED_IP"     # customer-supplied range
    assert custom[("ClaudeBot", "1.2.3.4")]["status"] == "UNVERIFIED_IP"   # outside the customer's ranges

    c = registry.classify(GPT_UA, "/", v[("GPTBot", GPT_IP)], product_keys=set(), url_key="acmeshoes.in/")
    assert c["intent"] == "TRAINING" and c["confidence"] == 0.95 and c["verification"] == "VERIFIED_IP" and len(c["evidence"]) >= 2
    sp = registry.classify(GPT_UA, "/", v[("GPTBot", SPOOF_IP)], product_keys=set(), url_key="x")
    assert sp["verification"] == "UNVERIFIED_IP" and sp["confidence"] < 0.5 and "spoofed" in " ".join(sp["evidence"])
    shop = registry.classify(CHATGPT_USER, "/collections/a", {"status": "USER_AGENT_ONLY"}, product_keys={"acmeshoes.in/collections/a"},
                             url_key="acmeshoes.in/collections/a")
    assert shop["intent"] == "SHOPPING_AGENT" and "catalogue product" in " ".join(shop["evidence"])
    assert registry.classify(STORE_UA, "/", None, product_keys=set(), url_key="x")["intent"] == "SHOPPING_AGENT"
    assert registry.classify("Mozilla/5.0 (compatible; AhrefsBot/7.0)", "/", None, product_keys=set(), url_key="x")["intent"] == "OTHER"
    unk = registry.classify("WeirdCrawler/0.1", "/", None, product_keys=set(), url_key="x")
    assert unk["intent"] == "UNKNOWN" and unk["verification"] == "UNKNOWN"
    assert registry.identify("Google-Extended") is None  # robots token only, never a user agent
    assert not registry.is_automation(HUMAN_UA) and registry.is_automation(GPT_UA) and registry.is_automation("")


# ------------------------------------------------------------------------------ end to end
@pytest.fixture
def env(tmp_path, monkeypatch, net):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setattr(ingest, "RAW_ROOT", tmp_path / "raw")
    monkeypatch.setattr(alerts, "_last", {})


def _signup(c: TestClient) -> None:
    assert c.post("/api/v1/auth/signup", json={"full_name": "Ops", "email": f"ct_{uuid.uuid4().hex[:8]}@example.com",
                                               "password": "OwnerPass1", "organization_name": f"CT {uuid.uuid4().hex[:6]}"}).status_code == 200


def _project(c: TestClient) -> str:
    return c.post("/api/v1/projects", json={"primary_domain": "acmeshoes.in"}).json()["project_id"]


def test_cloudflare_ingestion_dedupe_tenancy_analytics_and_source_events(env):
    from app.main import app

    c = TestClient(app)
    _signup(c)
    pid = _project(c)
    b = f"/api/v1/projects/{pid}/crawler-telemetry"
    src = c.post(b + "/sources", json={"provider": "cloudflare", "name": "Prod zone"}).json()
    token, sid = src["token"], src["source_id"]
    assert token.startswith("ctk_") and "header_X-Dristik-Token=" in src["setup"]["steps"][1]
    assert "token" not in c.get(b + "/sources").json()["sources"][0]  # never shown again

    lines = [cf(GPT_IP, GPT_UA, "/", ray="a1"), cf(GPT_IP, GPT_UA, "/pricing", 403, ray="a2"), cf(SPOOF_IP, GPT_UA, "/", ray="a3"),
             cf("9.9.9.9", CLAUDE_UA, "/blog/", ray="a4", cache="miss", ttfb=120), cf("8.8.8.8", HUMAN_UA, "/", ray="a5"),
             cf(GPT_IP, GPT_UA, "/", host="evil.example", ray="a6"), "{broken"]
    body = gzip.compress("\n".join(lines).encode())
    url = f"/api/v1/telemetry/ingest/{sid}"
    assert c.post(url, content=body).status_code == 401
    assert c.post(url, content=body, headers={"X-Dristik-Token": "ctk_wrong"}).status_code == 401
    assert c.post("/api/v1/telemetry/ingest/cts_nope", content=body, headers={"X-Dristik-Token": token}).status_code == 401
    r = c.post(url, content=body, headers={"X-Dristik-Token": token, "Content-Encoding": "gzip"}).json()
    assert r["status"] == "partial" and r["stored"] == 4 and r["human"] == 1 and r["foreign_host"] == 1 and r["rejected"] == 1
    # The same delivery again is acknowledged as a duplicate and not processed.
    again = c.post(url, content=body, headers={"Authorization": f"Bearer {token}"}).json()
    assert again["status"] == "duplicate" and again["stored"] == 0
    # An overlapping delivery stores only the new event.
    r2 = c.post(url, content="\n".join([lines[0], cf(GPT_IP, GPT_UA, "/new", ray="a7")]), headers={"X-Dristik-Token": token}).json()
    assert r2["stored"] == 1 and r2["duplicates"] == 1

    s = c.get(b + "/summary").json()
    t = s["totals"]
    assert t["requests"] == 5 and t["verified_requests"] == 3 and t["unverified_ip_requests"] == 1 and t["user_agent_only_requests"] == 1
    assert t["ai_verified_share"]["value"] == 60.0 and t["errors"]["403"] == 1 and t["unique_urls"] == 4
    assert t["share_of_all_traffic"]["denominator"] == 6 and t["errors"]["waf_reporting"]["reported_by"] == ["Prod zone"]
    gpt = next(x for x in s["bots"] if x["bot"] == "GPTBot")
    assert gpt["requests"] == 4 and gpt["verified"] == 3 and gpt["unverified"] == 1

    # Every number links to real source events, and each event to its delivery and raw log line.
    ev = c.get(b + "/events", params={"verification": "UNVERIFIED_IP"}).json()["events"]
    assert len(ev) == 1 and ev[0]["ip"] == SPOOF_IP
    d = c.get(b + f"/events/{ev[0]['event_id']}").json()
    assert d["raw_status"] == "available" and json.loads(d["raw_line"])["RayID"] == "a3" and d["batch"]["auth_method"] == "header_token"
    assert "spoofed" in " ".join(d["evidence"]) and d["verification_detail"]

    hist = c.get(b + "/batches").json()["batches"]
    assert [h["status"] for h in hist] == ["accepted", "duplicate", "partial"] and "raw_path" not in hist[0]
    bad = c.get(b + f"/batches/{hist[2]['batch_id']}").json()
    assert {e["error"] for e in bad["errors"]} == {"not valid JSON", "host evil.example is not one of this project's domains"}

    v = c.get(b + "/verification").json()
    g = next(x for x in v["bots"] if x["bot"] == "GPTBot")
    assert g["states"]["VERIFIED_IP"] == 3 and g["spoofed_ips"][0]["ip"] == SPOOF_IP
    assert next(x for x in v["bots"] if x["bot"] == "ClaudeBot")["states"]["USER_AGENT_ONLY"] == 1

    ud = c.get(b + "/urls/detail", params={"url_key": "acmeshoes.in/"}).json()
    row = next(x for x in ud["crawlers"] if x["bot"] == "GPTBot")
    assert row["requests"] == 2 and row["verified"] == 1 and row["unverified"] == 1 and ud["recent_events"]
    assert c.get(b + "/urls", params={"search": "pricing"}).json()["urls"][0]["errors"] == 1
    er = c.get(b + "/errors").json()
    assert er["by_status"][0]["status"] == 403 and er["by_status"][0]["sample_event_ids"]
    perf = c.get(b + "/performance").json()
    assert perf["cache_hit_ratio"]["numerator"] == 4 and perf["latency_ms"]["n"] == 5
    tl = c.get(b + "/timeline", params={"group_by": "verification"}).json()
    assert set(tl["groups"]) == {"VERIFIED_IP", "UNVERIFIED_IP", "USER_AGENT_ONLY"}
    bx = c.get(b + "/bots", params={"intent": "TRAINING"}).json()["bots"]
    assert {x["bot"] for x in bx} == {"GPTBot", "ClaudeBot"} and bx[0]["evidence"] and bx[0]["sample_event_ids"]

    # Tenant isolation: another organisation sees nothing and cannot use this project's source.
    other = TestClient(app)
    _signup(other)
    assert other.get(b + "/summary").status_code == 404
    opid = _project(other)
    osrc = other.post(f"/api/v1/projects/{opid}/crawler-telemetry/sources", json={"provider": "cloudflare", "name": "x"}).json()
    assert c.post(url, content=cf(GPT_IP, GPT_UA, "/z", ray="zz"), headers={"X-Dristik-Token": osrc["token"]}).status_code == 401

    # Rate limiting and pausing.
    c.put(b + "/settings", json={"rate_limit_per_minute": 10})
    codes = [c.post(url, content=cf(GPT_IP, GPT_UA, f"/r{i}", ray=f"rl{i}"), headers={"X-Dristik-Token": token}) for i in range(12)]
    assert codes[-1].status_code == 429 and codes[-1].headers.get("Retry-After")
    c.patch(b + f"/sources/{sid}", json={"status": "paused"})
    assert c.post(url, content=cf(GPT_IP, GPT_UA, "/p", ray="p1"), headers={"X-Dristik-Token": token}).status_code == 403
    rot = c.post(b + f"/sources/{sid}/rotate").json()
    assert rot["token"] != token

    # The standalone PDF report and the audit book's GEO chapter show the same telemetry.
    rep = c.get(f"/api/v1/projects/{pid}/reports/modules/crawler_telemetry", params={"format": "html"}).text
    assert "AI Crawler Telemetry" in rep and "GPTBot" in rep and "failed the IP check" in rep and "could not be rendered" not in rep


def test_vercel_signature_generic_hmac_replay_firehose_and_fastly(env):
    from app.main import app

    c = TestClient(app)
    _signup(c)
    pid = _project(c)
    b = f"/api/v1/projects/{pid}/crawler-telemetry"
    assert c.post(b + "/sources", json={"provider": "vercel", "name": "v"}).status_code == 400  # secret required
    v = c.post(b + "/sources", json={"provider": "vercel", "name": "Vercel", "vercel_secret": "vsec", "vercel_verify_token": "vt-123"}).json()
    url = f"/api/v1/telemetry/ingest/{v['source_id']}"
    assert c.get(url).headers["x-vercel-verify"] == "vt-123"
    body = json.dumps([{"id": "1", "requestId": "vr1", "proxy": {"timestamp": int(time.time() * 1000) - 60000, "method": "GET", "host": "acmeshoes.in",
                                                              "path": "/", "userAgent": [GOOGLE_UA], "statusCode": 200, "clientIp": GOOGLE_IP}}]).encode()
    assert c.post(url, content=body, headers={"X-Dristik-Token": v["token"]}).status_code == 401  # signature required
    assert c.post(url, content=body, headers={"x-vercel-signature": "bad"}).status_code == 401
    good = hmac.new(b"vsec", body, hashlib.sha1).hexdigest()
    r = c.post(url, content=body, headers={"x-vercel-signature": good})
    assert r.status_code == 200 and r.json()["stored"] == 1 and r.headers["x-vercel-verify"] == "vt-123"
    ev = c.get(b + "/events").json()["events"][0]
    assert ev["verification"] == "VERIFIED_IP" and ev["intent"] == "INDEXER" and ev["provider"] == "vercel"

    g = c.post(b + "/sources", json={"provider": "generic", "name": "Nginx", "require_signature": True}).json()
    gurl = f"/api/v1/telemetry/ingest/{g['source_id']}"
    line = f'{GPT_IP} - - [{(datetime.now(timezone.utc) - timedelta(minutes=3)).strftime("%d/%b/%Y:%H:%M:%S +0000")}] "GET / HTTP/1.1" 200 10 "-" "{GPT_UA}"'.encode()
    assert c.post(gurl, content=line, headers={"Authorization": f"Bearer {g['token']}"}).status_code == 401  # signing required

    def signed(nonce, when=None):
        t = str(int(when or time.time()))
        sig = hmac.new(g["signing_secret"].encode(), f"{t}.{nonce}.".encode() + line, hashlib.sha256).hexdigest()
        return {"X-Dristik-Timestamp": t, "X-Dristik-Nonce": nonce, "X-Dristik-Signature": sig}

    assert c.post(gurl, content=line, headers=signed("n1")).json()["stored"] == 1
    assert c.post(gurl, content=line, headers=signed("n1")).status_code == 409           # replayed nonce
    assert c.post(gurl, content=line, headers=signed("n2", time.time() - 900)).status_code == 401  # outside the window
    assert c.post(gurl, content=line, headers=signed("n3")).json()["status"] == "duplicate"  # same body already accepted

    fh = c.post(b + "/sources", json={"provider": "cloudfront_realtime", "name": "CF RT",
                                      "fields": ["timestamp", "c-ip", "sc-status", "sc-bytes", "cs-method", "x-host-header", "cs-uri-stem",
                                                 "cs-user-agent", "x-edge-request-id", "x-edge-result-type"]}).json()
    rec = "\t".join([f"{time.time() - 120:.3f}", GPT_IP, "200", "800", "GET", "acmeshoes.in", "/shop/a", "GPTBot/1.2", "rt-1", "Hit"]) + "\n"
    env_body = json.dumps({"requestId": "fh-1", "timestamp": 1, "records": [{"data": base64.b64encode(rec.encode()).decode()}]})
    furl = f"/api/v1/telemetry/firehose/{fh['source_id']}"
    assert c.post(furl, content=env_body, headers={"X-Amz-Firehose-Access-Key": "nope"}).json()["errorMessage"]
    ok = c.post(furl, content=env_body, headers={"X-Amz-Firehose-Access-Key": fh["token"], "X-Amz-Firehose-Request-Id": "fh-1"})
    assert ok.status_code == 200 and ok.json()["requestId"] == "fh-1"
    env2 = json.dumps({"requestId": "fh-1", "timestamp": 2, "records": [{"data": base64.b64encode(rec.encode()).decode()}]})
    c.post(furl, content=env2, headers={"X-Amz-Firehose-Access-Key": fh["token"]})
    assert c.get(b + "/batches", params={"source_id": fh["source_id"]}).json()["batches"][0]["status"] == "duplicate"  # same Firehose request id

    c.post(b + "/sources", json={"provider": "fastly", "name": "Fastly", "service_ids": ["SU1Z0isxPaozGVKXdv0eY"]})
    ch = c.get("/.well-known/fastly/logging/challenge").text
    assert hashlib.sha256(b"SU1Z0isxPaozGVKXdv0eY").hexdigest() in ch


def test_s3_signature_vector_and_cloudfront_pull(env, monkeypatch):
    from app.main import app

    # AWS Signature V4 documentation example (GET Bucket, list objects).
    h = s3.signed_headers("GET", "examplebucket.s3.amazonaws.com", "/", {"max-keys": "2", "prefix": "J"}, "us-east-1",
                          "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", datetime(2013, 5, 24, tzinfo=timezone.utc))
    assert h["Authorization"].endswith("Signature=34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7")

    c = TestClient(app)
    _signup(c)
    pid = _project(c)
    b = f"/api/v1/projects/{pid}/crawler-telemetry"
    src = c.post(b + "/sources", json={"provider": "cloudfront", "name": "CloudFront", "s3_bucket": "acme-logs", "s3_prefix": "cf/",
                                       "aws_region": "ap-south-1", "aws_access_key_id": "AKIATEST", "aws_secret_access_key": "secret"}).json()
    assert "aws_secret_access_key" not in json.dumps(c.get(b + "/sources").json())
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    logfile = gzip.compress(("#Version: 1.0\n#Fields: date time x-edge-location sc-bytes c-ip cs-method cs(Host) cs-uri-stem sc-status "
                             "cs(Referer) cs(User-Agent) cs-uri-query x-edge-result-type x-edge-request-id x-host-header time-taken\n" +
                             "\t".join([day, (datetime.now(timezone.utc) - timedelta(minutes=10)).strftime("%H:%M:%S"), "BOM", "700", GOOGLE_IP,
                                        "GET", "d1.cloudfront.net", "/", "200", "-", "Googlebot/2.1", "-", "Hit", "cf-1", "acmeshoes.in", "0.05"]) + "\n").encode())
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        assert req.headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIATEST/") and "/ap-south-1/s3/" in req.headers["Authorization"]
        if req.url.path == "/":
            after = req.url.params.get("start-after")
            items = "" if after else "<Contents><Key>cf/E1.2026-12-01-10.abc.gz</Key><Size>200</Size></Contents>"
            return httpx.Response(200, text=f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{items}</ListBucketResult>')
        return httpx.Response(200, content=logfile)

    monkeypatch.setattr(s3, "transport", httpx.MockTransport(handler))
    r = c.post(b + f"/sources/{src['source_id']}/pull").json()
    assert r["files"] == 1 and r["cursor"] == "cf/E1.2026-12-01-10.abc.gz"
    assert c.get(b + "/summary").json()["totals"]["verified_requests"] == 1
    assert c.post(b + f"/sources/{src['source_id']}/pull").json()["files"] == 0
    assert "start-after=cf%2FE1.2026-12-01-10.abc.gz" in str(seen[-1].url)

    # Uploading a downloaded log file into the same source.
    up = c.post(b + f"/sources/{src['source_id']}/upload", content=logfile)
    assert up.json()["status"] == "duplicate"


def test_alert_rules_lifecycle(env):
    from app.main import app
    from app.crawler_telemetry import store

    c = TestClient(app)
    _signup(c)
    pid = _project(c)
    b = f"/api/v1/projects/{pid}/crawler-telemetry"
    src = c.post(b + "/sources", json={"provider": "cloudflare", "name": "Zone"}).json()
    c.put(b + "/settings", json={"important_urls": ["https://acmeshoes.in/products/runner"]})
    lines = [cf(GPT_IP, GPT_UA, "/checkout", 403, ray=f"f{i}") for i in range(6)]
    lines += [cf(GOOGLE_IP, GOOGLE_UA, "/products/runner", 404, ray="g404")]
    lines += [cf(SPOOF_IP, GPT_UA, f"/s{i}", ray=f"s{i}") for i in range(20)]
    lines += [cf(GOOGLE_IP, STORE_UA, "/products/runner", 200, ray="st1")]
    lines += [cf(GOOGLE_IP, GOOGLE_UA, "/x", 502, ray=f"e{i}") for i in range(3)]
    c.post(f"/api/v1/telemetry/ingest/{src['source_id']}", content="\n".join(lines), headers={"X-Dristik-Token": src["token"]})
    c.post(b + "/alerts/evaluate")
    al = {a["rule"]: a for a in c.get(b + "/alerts").json()["alerts"]}
    assert al["repeated_403"]["severity"] == "critical" and al["repeated_403"]["subject"] == "GPTBot" and len(al["repeated_403"]["evidence"]) == 5
    assert al["product_404"]["subject"] == "acmeshoes.in/products/runner" and al["product_404"]["detail"]["why_important"] == "marked important"
    assert al["spoofed_crawler"]["detail"]["count"] == 20 and al["new_shopping_agent"]["subject"] == "Storebot-Google"
    assert al["crawler_5xx"]["subject"] == "Googlebot"
    # Evaluating again updates in place instead of duplicating.
    c.post(b + "/alerts/evaluate")
    again = c.get(b + "/alerts").json()["alerts"]
    assert len([a for a in again if a["rule"] == "repeated_403"]) == 1 and next(a for a in again if a["rule"] == "repeated_403")["occurrences"] == al["repeated_403"]["occurrences"] + 1
    ack = c.post(b + f"/alerts/{al['repeated_403']['alert_id']}/acknowledge", json={}).json()
    assert ack["status"] == "acknowledged" and ack["acknowledged_by"]
    # Two days later the 24-hour conditions have cleared: alerts resolve themselves.
    org = c.get(b + "/sources").json()["sources"][0]
    org_row = next(r for r in store.active_projects() if r[1] == pid)
    alerts.evaluate(org_row[0], pid, now=datetime.now(timezone.utc) + timedelta(days=2))
    st = {a["rule"]: a["status"] for a in c.get(b + "/alerts").json()["alerts"]}
    assert st["repeated_403"] == "resolved" and st["spoofed_crawler"] == "resolved"
    assert org["last_status"] == "accepted"
