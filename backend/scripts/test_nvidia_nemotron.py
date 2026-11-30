"""
Phase 1 Controlled Experiment: NVIDIA Nemotron Streaming, Thinking & Source-Grounding Benchmark.

Runs three isolated tests (no production code modified):
  - Test A: API baseline (NVIDIA documented config + streaming)
  - Test B: Single production Python file audit with thinking ENABLED
  - Test C: Same file, same prompt, same budget with thinking DISABLED

Artifacts saved to nemotron_audit/ (NEVER persists raw reasoning_content or API keys):
  - visible_<test>_<timestamp>.json
  - metadata_<test>_<timestamp>.json
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = BACKEND_ROOT / "nemotron_audit"
DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
DEFAULT_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_TARGET_FILE = "app/connectors/llm_resolver.py"

REQUIRED_FINDING_FIELDS = (
    "finding_id",
    "title",
    "severity",
    "file",
    "evidence",
    "root_cause",
    "impact",
    "recommended_fix",
    "confidence",
)
REQUIRED_EVIDENCE_FIELDS = ("start_line", "end_line", "symbol", "code_excerpt")


def _load_env_file(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _extract_symbols(source: str) -> Set[str]:
    symbols: Set[str] = set()
    try:
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                symbols.add(node.name)
            elif isinstance(node, ast.Name):
                symbols.add(node.id)
            elif isinstance(node, ast.Attribute):
                symbols.add(node.attr)
    except SyntaxError:
        pass
    return symbols


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _strip_code_fences(text: str) -> str:
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def validate_findings(
    visible_text: str,
    target_rel_path: str,
    target_abs_path: Path,
) -> Dict[str, Any]:
    """Parse JSON and validate every finding's evidence against the real source file."""
    result: Dict[str, Any] = {
        "json_valid": False,
        "schema_valid": False,
        "total_findings": 0,
        "verified_findings": 0,
        "unverified_findings": 0,
        "findings_report": [],
        "error": None,
    }
    cleaned = _strip_code_fences(visible_text)
    if not cleaned:
        result["error"] = "Empty visible response"
        return result
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        result["error"] = f"JSONDecodeError: {exc}"
        return result

    result["json_valid"] = True
    findings = payload.get("findings") if isinstance(payload, dict) else (payload if isinstance(payload, list) else None)
    if not isinstance(findings, list):
        result["error"] = "Top-level JSON must be an object with a 'findings' list"
        return result

    source_text = target_abs_path.read_text(encoding="utf-8")
    source_lines = source_text.splitlines()
    total_lines = len(source_lines)
    ast_symbols = _extract_symbols(source_text)

    all_schema_ok = True
    verified_count = 0
    unverified_count = 0

    for idx, f in enumerate(findings):
        errs: List[str] = []
        if not isinstance(f, dict):
            all_schema_ok = False
            unverified_count += 1
            result["findings_report"].append({"index": idx, "verified": False, "errors": ["Finding is not an object"]})
            continue

        missing = [k for k in REQUIRED_FINDING_FIELDS if k not in f or f[k] in (None, "", [])]
        if missing:
            all_schema_ok = False
            errs.append(f"Missing required fields: {', '.join(missing)}")

        f_file = str(f.get("file") or "").strip()
        if f_file and f_file != target_rel_path and not f_file.endswith(target_rel_path):
            errs.append(f"File mismatch: cited '{f_file}', expected '{target_rel_path}'")

        ev_list = f.get("evidence")
        if not isinstance(ev_list, list) or not ev_list:
            all_schema_ok = False
            errs.append("Evidence must be a non-empty list")
        else:
            for eidx, ev in enumerate(ev_list):
                if not isinstance(ev, dict):
                    errs.append(f"evidence[{eidx}] is not an object")
                    continue
                emiss = [k for k in REQUIRED_EVIDENCE_FIELDS if k not in ev or ev[k] in (None, "")]
                if emiss:
                    all_schema_ok = False
                    errs.append(f"evidence[{eidx}] missing fields: {', '.join(emiss)}")
                    continue
                try:
                    s_line = int(ev["start_line"])
                    e_line = int(ev["end_line"])
                except (TypeError, ValueError):
                    errs.append(f"evidence[{eidx}] non-integer line numbers")
                    continue
                if s_line < 1 or e_line < s_line or e_line > total_lines:
                    errs.append(f"evidence[{eidx}] line range {s_line}-{e_line} out of bounds (1..{total_lines})")
                    continue

                # Check quoted code excerpt against actual source slice (+/- 1 line tolerance for boundary whitespace)
                actual_slice = "\n".join(source_lines[max(0, s_line - 1) : min(total_lines, e_line)])
                quoted = str(ev["code_excerpt"])
                if _norm_ws(quoted) not in _norm_ws(actual_slice):
                    # Also check +/- 2 lines in case of off-by-one line number
                    wider_slice = "\n".join(source_lines[max(0, s_line - 3) : min(total_lines, e_line + 2)])
                    if _norm_ws(quoted) in _norm_ws(wider_slice):
                        errs.append(f"evidence[{eidx}] code_excerpt found near lines {s_line}-{e_line} (line range slightly off)")
                    else:
                        errs.append(f"evidence[{eidx}] code_excerpt does not match source lines {s_line}-{e_line}")

                sym = str(ev["symbol"]).strip()
                if sym and sym not in ast_symbols and sym not in actual_slice:
                    errs.append(f"evidence[{eidx}] symbol '{sym}' not found in source")

        is_verified = len(errs) == 0
        if is_verified:
            verified_count += 1
        else:
            unverified_count += 1
        result["findings_report"].append({
            "finding_id": f.get("finding_id", f"idx_{idx}"),
            "title": str(f.get("title", ""))[:100],
            "severity": f.get("severity"),
            "verified": is_verified,
            "errors": errs,
        })

    result["schema_valid"] = all_schema_ok
    result["total_findings"] = len(findings)
    result["verified_findings"] = verified_count
    result["unverified_findings"] = unverified_count
    return result


def stream_nvidia_request(
    *,
    api_key: str,
    base_url: str,
    model: str,
    messages: List[Dict[str, str]],
    enable_thinking: bool,
    max_tokens: int = 16384,
    temperature: float = 1.0,
    top_p: float = 0.95,
) -> Tuple[str, Dict[str, Any]]:
    """Stream an NVIDIA NIM chat completion, separating visible content from reasoning metadata."""
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    body: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": enable_thinking},
    }

    timeout = httpx.Timeout(connect=15.0, read=180.0, write=30.0, pool=15.0)
    t0 = time.monotonic()
    ttft: Optional[float] = None
    visible_parts: List[str] = []
    returned_model: Optional[str] = None
    request_id: Optional[str] = None
    finish_reason: Optional[str] = None
    usage: Dict[str, Any] = {}
    stream_completed = False
    incomplete = False
    http_status: Optional[int] = None
    error_msg: Optional[str] = None

    try:
        with httpx.Client(timeout=timeout) as client:
            with client.stream("POST", url, headers=headers, json=body) as resp:
                http_status = resp.status_code
                request_id = resp.headers.get("x-request-id") or resp.headers.get("nvcf-reqid")
                if resp.status_code != 200:
                    err_body = resp.read().decode("utf-8", errors="replace")[:500]
                    error_msg = f"HTTP {resp.status_code}: {err_body}"
                    incomplete = True
                else:
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        if line.startswith("data:"):
                            data_str = line[5:].strip()
                            if data_str == "[DONE]":
                                stream_completed = True
                                break
                            try:
                                chunk = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            if not returned_model and chunk.get("model"):
                                returned_model = chunk["model"]
                            if not request_id and chunk.get("id"):
                                request_id = chunk["id"]
                            if chunk.get("usage"):
                                usage = chunk["usage"]
                            for choice in chunk.get("choices") or []:
                                delta = choice.get("delta") or {}
                                content_piece = delta.get("content")
                                if content_piece:
                                    if ttft is None:
                                        ttft = round(time.monotonic() - t0, 3)
                                    visible_parts.append(content_piece)
                                if choice.get("finish_reason"):
                                    finish_reason = choice["finish_reason"]
                    if not stream_completed:
                        incomplete = True
                        error_msg = error_msg or "Stream ended before [DONE]"
    except Exception as exc:
        incomplete = True
        error_msg = f"{type(exc).__name__}: {exc}"

    total_duration = round(time.monotonic() - t0, 3)
    visible_text = "".join(visible_parts)
    if finish_reason != "stop":
        incomplete = True

    comp_details = usage.get("completion_tokens_details") or {}
    reasoning_tokens = comp_details.get("reasoning_tokens")

    meta = {
        "requested_model": model,
        "returned_model": returned_model,
        "model_id_mismatch": bool(returned_model and returned_model != model),
        "request_id": request_id,
        "http_status": http_status,
        "enable_thinking": enable_thinking,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "top_p": top_p,
        "time_to_first_token": ttft,
        "total_duration_seconds": total_duration,
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "reasoning_tokens": reasoning_tokens,
        "visible_output_characters": len(visible_text),
        "finish_reason": finish_reason,
        "stream_completed": stream_completed,
        "incomplete": incomplete,
        "error": error_msg,
    }
    return visible_text, meta


def build_audit_messages(rel_path: str, source_text: str) -> List[Dict[str, str]]:
    numbered = "\n".join(f"{i:4d}: {line}" for i, line in enumerate(source_text.splitlines(), start=1))
    system_prompt = (
        "You are a senior Python security and reliability auditor. "
        "Analyze the provided Python source file and return ONLY a valid JSON object matching this exact schema:\n"
        '{"findings": [{"finding_id": "NEM-001", "title": "...", "severity": "high|medium|low", '
        f'"file": "{rel_path}", '
        '"evidence": [{"start_line": 1, "end_line": 5, "symbol": "func_or_class_name", "code_excerpt": "exact verbatim code from those lines"}], '
        '"root_cause": "...", "impact": "...", "recommended_fix": "...", "confidence": "high|medium|low"}]}\n'
        "Rules:\n"
        "1. Return ONLY raw JSON (no markdown fences, no prose outside JSON).\n"
        "2. Every finding MUST cite exact line numbers and verbatim code_excerpt from the provided source.\n"
        "3. Report only genuine defects or reliability/security risks directly demonstrated by the code. "
        "If no defects exist, return {\"findings\": []}."
    )
    user_prompt = f"Audit the following production Python file `{rel_path}`:\n\n{numbered}"
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 1 NVIDIA Nemotron comparative benchmark")
    parser.add_argument("--file", default=DEFAULT_TARGET_FILE, help="Relative path under backend/ to audit")
    parser.add_argument("--model", default=None, help="Override NVIDIA model ID")
    parser.add_argument("--max-tokens", type=int, default=16384)
    args = parser.parse_args()

    _load_env_file(BACKEND_ROOT / ".env")
    api_key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not api_key:
        print("ERROR: NVIDIA_API_KEY is not set in environment or backend/.env", file=sys.stderr)
        return 2

    base_url = os.environ.get("NVIDIA_BASE_URL", DEFAULT_BASE_URL).strip() or DEFAULT_BASE_URL
    model = args.model or os.environ.get("NVIDIA_MODEL") or DEFAULT_MODEL
    target_rel = args.file
    target_abs = (BACKEND_ROOT / target_rel).resolve()
    if not target_abs.is_file():
        print(f"ERROR: Target file not found: {target_abs}", file=sys.stderr)
        return 2

    source_text = target_abs.read_text(encoding="utf-8")
    source_sha256 = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    ts = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    results: Dict[str, Dict[str, Any]] = {}

    # Test A: API baseline (reproduce NVIDIA documented config)
    print(f"\n[Test A] API Baseline (enable_thinking=True, stream=True, max_tokens={args.max_tokens})...")
    vis_a, meta_a = stream_nvidia_request(
        api_key=api_key,
        base_url=base_url,
        model=model,
        messages=[{"role": "user", "content": 'Return ONLY valid JSON: {"status": "ok", "sum": 17 + 25}'}],
        enable_thinking=True,
        max_tokens=args.max_tokens,
    )
    meta_a["test"] = "A_baseline"
    try:
        json.loads(_strip_code_fences(vis_a))
        meta_a["json_valid"] = True
    except Exception:
        meta_a["json_valid"] = False
    (OUT_DIR / f"visible_A_{ts}.json").write_text(vis_a, encoding="utf-8")
    (OUT_DIR / f"metadata_A_{ts}.json").write_text(json.dumps(meta_a, indent=2), encoding="utf-8")
    results["A"] = meta_a
    print(f"  -> status={meta_a['http_status']} finish={meta_a['finish_reason']} ttft={meta_a['time_to_first_token']}s "
          f"dur={meta_a['total_duration_seconds']}s vis_chars={meta_a['visible_output_characters']} json_valid={meta_a['json_valid']} "
          f"reasoning_toks={meta_a['reasoning_tokens']} returned_model={meta_a['returned_model']}")

    audit_msgs = build_audit_messages(target_rel, source_text)

    # Test B: Thinking ENABLED on production file
    print(f"\n[Test B] Production File Audit — Thinking ENABLED ({target_rel})...")
    vis_b, meta_b = stream_nvidia_request(
        api_key=api_key,
        base_url=base_url,
        model=model,
        messages=audit_msgs,
        enable_thinking=True,
        max_tokens=args.max_tokens,
    )
    val_b = validate_findings(vis_b, target_rel, target_abs)
    meta_b.update({
        "test": "B_thinking_enabled",
        "target_file": target_rel,
        "source_sha256": source_sha256,
        "json_valid": val_b["json_valid"],
        "validation": val_b,
    })
    (OUT_DIR / f"visible_B_{ts}.json").write_text(vis_b, encoding="utf-8")
    (OUT_DIR / f"metadata_B_{ts}.json").write_text(json.dumps(meta_b, indent=2), encoding="utf-8")
    results["B"] = meta_b
    print(f"  -> status={meta_b['http_status']} finish={meta_b['finish_reason']} ttft={meta_b['time_to_first_token']}s "
          f"dur={meta_b['total_duration_seconds']}s vis_chars={meta_b['visible_output_characters']} json_valid={meta_b['json_valid']} "
          f"verified={val_b['verified_findings']}/{val_b['total_findings']} reasoning_toks={meta_b['reasoning_tokens']}")

    # Test C: Thinking DISABLED on same production file
    print(f"\n[Test C] Production File Audit — Thinking DISABLED ({target_rel})...")
    vis_c, meta_c = stream_nvidia_request(
        api_key=api_key,
        base_url=base_url,
        model=model,
        messages=audit_msgs,
        enable_thinking=False,
        max_tokens=args.max_tokens,
    )
    val_c = validate_findings(vis_c, target_rel, target_abs)
    meta_c.update({
        "test": "C_thinking_disabled",
        "target_file": target_rel,
        "source_sha256": source_sha256,
        "json_valid": val_c["json_valid"],
        "validation": val_c,
    })
    (OUT_DIR / f"visible_C_{ts}.json").write_text(vis_c, encoding="utf-8")
    (OUT_DIR / f"metadata_C_{ts}.json").write_text(json.dumps(meta_c, indent=2), encoding="utf-8")
    results["C"] = meta_c
    print(f"  -> status={meta_c['http_status']} finish={meta_c['finish_reason']} ttft={meta_c['time_to_first_token']}s "
          f"dur={meta_c['total_duration_seconds']}s vis_chars={meta_c['visible_output_characters']} json_valid={meta_c['json_valid']} "
          f"verified={val_c['verified_findings']}/{val_c['total_findings']} reasoning_toks={meta_c['reasoning_tokens']}")

    print(f"\nArtifacts written to: {OUT_DIR} (timestamp {ts})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
