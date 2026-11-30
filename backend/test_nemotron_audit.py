
import os
import re
import json
import time
import requests

from pathlib import Path
from datetime import datetime

# ============================================================
# DRISTIK - NVIDIA NEMOTRON DIAGNOSTIC AUDIT
# ============================================================

ROOT = Path.cwd()

OUTPUT_DIR = ROOT / "nemotron_audit"
OUTPUT_DIR.mkdir(exist_ok=True)

BASE_URL = os.getenv(
    "NVIDIA_BASE_URL",
    "https://integrate.api.nvidia.com/v1"
)

API_KEY = os.getenv("NVIDIA_API_KEY")

MODEL = os.getenv(
    "NVIDIA_MODEL",
    "nvidia/nemotron-3.5-super-vl-120b-a12b"
)

MAX_TOKENS = 8192

# Focused source collection limits
MAX_FILES = 6
MAX_FILE_CHARS = 14000
MAX_SOURCE_CHARS = 65000

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "site-packages",
    "migrations",
    "dist",
    "build",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "tests",
    "test",
}

EXCLUDED_FILES = {
    "test_nemotron_audit.py",
}

# ============================================================
# VALIDATION
# ============================================================

if not API_KEY:
    raise RuntimeError(
        "NVIDIA_API_KEY missing. "
        "Load your .env using python-dotenv or set it in your shell."
    )

if not BASE_URL:
    raise RuntimeError("NVIDIA_BASE_URL missing.")

if not MODEL:
    raise RuntimeError("NVIDIA_MODEL missing.")


# ============================================================
# FILE DISCOVERY
# ============================================================

KEYWORDS = {
    "canonical": 12,
    "seo": 10,
    "crawler": 8,
    "crawl": 7,
    "evidence": 7,
    "analyzer": 7,
    "analysis": 5,
    "metadata": 5,
    "audit": 5,
    "finding": 5,
    "scoring": 4,
    "serializer": 5,
    "schema": 3,
    "robots": 4,
    "sitemap": 4,
    "service": 2,
    "router": 2,
    "report": 2,
}


def excluded(path):
    return any(part.lower() in EXCLUDED_DIRS for part in path.parts)


def score_file(path):
    name = path.name.lower()
    relative = str(path.relative_to(ROOT)).lower()

    score = 0

    for keyword, weight in KEYWORDS.items():

        if keyword in name:
            score += weight * 3

        elif keyword in relative:
            score += weight

    # Prefer actual application implementation.
    if "app/seo/" in relative:
        score += 30

    if relative.startswith("app/"):
        score += 5

    # Avoid configuration and unrelated utility files.
    if "config" in name:
        score -= 5

    return score


def discover_files():

    candidates = []

    print("\nSearching production source files...\n")

    for path in ROOT.rglob("*.py"):

        if excluded(path):
            continue

        if path.name in EXCLUDED_FILES:
            continue

        if (
            path.name.startswith("test_")
            or path.name.endswith("_test.py")
            or path.name == "conftest.py"
        ):
            continue

        try:
            size = path.stat().st_size
        except OSError:
            continue

        if size > 2_000_000:
            continue

        score = score_file(path)

        if score > 0:
            candidates.append((score, path))

    candidates.sort(
        key=lambda item: item[0],
        reverse=True
    )

    selected = candidates[:MAX_FILES]

    for score, path in selected:
        print(
            f"[{score:03d}] "
            f"{path.relative_to(ROOT)}"
        )

    print("\nCandidates:", len(candidates))
    print("Selected production files:", len(selected))

    return [path for _, path in selected]


# ============================================================
# SOURCE EXTRACTION
# ============================================================

def read_sources(files):

    sections = []
    total_chars = 0

    for path in files:

        try:
            content = path.read_text(
                encoding="utf-8",
                errors="replace"
            )

        except Exception as error:
            print("Read error:", path, error)
            continue

        original_length = len(content)

        if original_length > MAX_FILE_CHARS:
            content = content[:MAX_FILE_CHARS]
            content += "\n[FILE TRUNCATED BY TEST SCRIPT]"

        remaining = MAX_SOURCE_CHARS - total_chars

        if remaining <= 0:
            break

        content = content[:remaining]

        section = (
            "\n\n"
            + "=" * 70
            + f"\nFILE: {path.relative_to(ROOT)}\n"
            + "=" * 70
            + "\n"
            + content
        )

        sections.append(section)
        total_chars += len(section)

        print(
            f"Loaded: {path.relative_to(ROOT)} "
            f"({len(content)} chars)"
        )

    return "\n".join(sections), total_chars


# ============================================================
# INVESTIGATION PROMPT
# ============================================================

def build_prompt(source):

    return """
You are a senior Python backend engineer and software auditor.

You are investigating the actual production source code
of Dristik, an evidence-based website intelligence platform.

TASK:
Perform a focused investigation of canonical URL and SEO
analysis logic.

IMPORTANT RULES:

1. Use only supplied source code.
2. Never invent functions, classes, file paths or line numbers.
3. Distinguish verified facts from assumptions.
4. Follow actual implementation logic.
5. Identify deterministic logic separately from AI logic.
6. Verify evidence provenance.
7. Do not fabricate website metrics or findings.
8. Identify missing dependencies and missing context.
9. Do not claim a feature works simply because it exists.
10. Explain exactly why a verified defect occurs.

INVESTIGATE:

A. EXECUTION FLOW
- Identify available entry points.
- Identify relevant classes and functions.
- Trace calls between supplied components.
- Explain the data flow.

B. CRAWLING
- How are pages fetched?
- How are redirects handled?
- How are canonical URLs extracted?
- How are errors handled?

C. EVIDENCE
- Where does canonical evidence originate?
- How is it represented?
- Are raw observations preserved?
- Can missing evidence be confused with a failed crawl?

D. SEO ANALYSIS
- How are canonical URLs validated?
- Are relative URLs resolved correctly?
- Are multiple canonical tags handled?
- Are self-referencing and cross-domain canonicals distinguished?
- Are edge cases handled?

E. AI ANALYSIS
- Is AI involved in this subsystem?
- What evidence reaches the AI?
- Are unsupported claims possible?
- Is the model response validated?

F. SERIALIZATION
- How are findings represented?
- Are important fields preserved?
- Are errors and missing values represented correctly?

G. DEFECTS
For each confirmed defect, explain:
- Exact source file.
- Function or class.
- Relevant line numbers if verifiable.
- Actual behavior.
- Expected behavior.
- Root cause.
- Concrete correction.
- Regression test.

RETURN A SINGLE VALID JSON OBJECT:

{
  "subsystem": "SEO Canonical Analysis",
  "investigation_status": "complete or partial",
  "execution_flow": [],
  "verified_components": [],
  "findings": [
    {
      "id": "SEO-CAN-001",
      "severity": "critical|high|medium|low",
      "title": "",
      "file": "",
      "function": "",
      "line_numbers": [],
      "observed_behavior": "",
      "expected_behavior": "",
      "root_cause": "",
      "evidence": [],
      "recommended_fix": "",
      "regression_test": "",
      "confidence": "high|medium|low"
    }
  ],
  "missing_context": [],
  "unverified_assumptions": [],
  "overall_assessment": ""
}

Do not invent defects when none can be verified.

SOURCE CODE:

""" + source


# ============================================================
# NVIDIA API REQUEST
# ============================================================

def run_analysis(prompt):

    url = BASE_URL.rstrip("/") + "/chat/completions"

    headers = {
        "Authorization": "Bearer " + API_KEY,
        "Content-Type": "application/json",
    }

    payload = {
        "model": MODEL,
        "messages": [
            {
                "role": "user",
                "content": prompt,
            }
        ],
        "max_tokens": MAX_TOKENS,
        "temperature": 0.1,
    }

    print("\nSending request to NVIDIA...")
    print("Requested model:", MODEL)
    print("Output budget:", MAX_TOKENS)

    started = time.time()

    response = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=(20, 300),
    )

    duration = round(time.time() - started, 2)

    print("\nHTTP:", response.status_code)
    print("Duration:", duration, "seconds")

    if not response.ok:
        print("API error:", response.text[:3000])
        response.raise_for_status()

    data = response.json()

    if not data.get("choices"):
        raise RuntimeError("No choices returned by API.")

    choice = data["choices"][0]
    message = choice.get("message", {})
    usage = data.get("usage", {})

    print("\n========== RESPONSE DIAGNOSTICS ==========")

    print("Returned model:", data.get("model"))
    print("Message fields:", list(message.keys()))

    print(
        "Reasoning content present:",
        bool(message.get("reasoning_content"))
    )

    print(
        "Reasoning content length:",
        len(message.get("reasoning_content") or "")
    )

    print(
        "Completion token details:",
        usage.get("completion_tokens_details")
    )

    print(
        "Prompt token details:",
        usage.get("prompt_tokens_details")
    )

    content = message.get("content") or ""

    result = {
        "model_requested": MODEL,
        "model_returned": data.get("model"),
        "finish_reason": choice.get("finish_reason"),
        "duration_seconds": duration,
        "completion_tokens": usage.get("completion_tokens"),
        "reasoning_tokens": usage.get("reasoning_tokens"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "completion_tokens_details": usage.get(
            "completion_tokens_details"
        ),
        "message_fields": list(message.keys()),
        "reasoning_content_present": bool(
            message.get("reasoning_content")
        ),
        "reasoning_content_length": len(
            message.get("reasoning_content") or ""
        ),
        "visible_output": bool(content),
        "output_characters": len(content),
        "content": content,
    }

    print("\n========== TOKEN USAGE ==========")

    for key in [
        "prompt_tokens",
        "completion_tokens",
        "reasoning_tokens",
        "total_tokens",
    ]:
        print(key + ":", result.get(key))

    print("Finish reason:", result["finish_reason"])
    print("Visible output:", result["visible_output"])
    print("Output characters:", result["output_characters"])

    return result


# ============================================================
# OUTPUT VALIDATION
# ============================================================

def validate_output(content):

    if not content.strip():
        return False, "Empty visible response", None

    cleaned = content.strip()

    cleaned = re.sub(
        r"^```(?:json)?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE
    )

    cleaned = re.sub(
        r"\s*```$",
        "",
        cleaned
    )

    try:
        parsed = json.loads(cleaned)

        if not isinstance(parsed, dict):
            return False, "JSON root is not an object", None

        required = {
            "subsystem",
            "investigation_status",
            "execution_flow",
            "findings",
            "overall_assessment",
        }

        missing = required - set(parsed.keys())

        if missing:
            return (
                False,
                "Missing required fields: " + str(sorted(missing)),
                parsed,
            )

        return True, "Valid JSON structure", parsed

    except json.JSONDecodeError as error:
        return False, str(error), None


# ============================================================
# SAVE OUTPUT
# ============================================================

def save_results(result):

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    raw_path = OUTPUT_DIR / f"audit_{timestamp}.txt"
    metadata_path = OUTPUT_DIR / f"metadata_{timestamp}.json"
    report_path = OUTPUT_DIR / f"audit_{timestamp}.json"

    content = result["content"]

    raw_path.write_text(
        content,
        encoding="utf-8"
    )

    valid, validation_message, parsed = validate_output(content)

    if valid:
        report_path.write_text(
            json.dumps(
                parsed,
                indent=2,
                ensure_ascii=False
            ),
            encoding="utf-8"
        )

    metadata = {
        key: value
        for key, value in result.items()
        if key != "content"
    }

    metadata["json_valid"] = valid
    metadata["validation_message"] = validation_message

    metadata_path.write_text(
        json.dumps(
            metadata,
            indent=2,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    print("\n========== OUTPUT FILES ==========")
    print("Raw:", raw_path)
    print("Metadata:", metadata_path)
    print("JSON report:", report_path if valid else "Not generated")

    print("\nJSON valid:", valid)
    print("Validation:", validation_message)

    return valid


# ============================================================
# MAIN
# ============================================================

def main():

    print("=" * 65)
    print("DRISTIK - NEMOTRON FOCUSED SOURCE CODE AUDIT")
    print("=" * 65)

    print("\nBackend:", ROOT)

    files = discover_files()

    if not files:
        raise RuntimeError("No production source files found.")

    source, total_chars = read_sources(files)

    if not source.strip():
        raise RuntimeError("No source code was loaded.")

    print("\nTotal source characters:", total_chars)

    prompt = build_prompt(source)

    print("Total prompt characters:", len(prompt))

    print(
        "\nNOTE: Selected source files will be transmitted "
        "to the NVIDIA API."
    )

    result = run_analysis(prompt)

    valid = save_results(result)

    print("\n" + "=" * 65)
    print("FINAL RESULT")
    print("=" * 65)

    if result["finish_reason"] != "stop":
        print("INCOMPLETE GENERATION")
        print("Finish reason:", result["finish_reason"])

    elif not result["visible_output"]:
        print("FAILED: No visible response.")

    elif not valid:
        print("FAILED: Invalid or incomplete JSON.")

    else:
        print("GENERATION SUCCESSFUL")
        print("JSON structure validated.")
        print("Source-level correctness still requires verification.")

    print("\nAudit output directory:", OUTPUT_DIR)


if __name__ == "__main__":
    main()

