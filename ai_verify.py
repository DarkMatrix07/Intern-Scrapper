"""AI-based company legitimacy screening for scraped job listings.

Sends one batched request per run to an Anthropic-messages-compatible
endpoint and returns a verdict per job. Designed to fail open: any error
returns an empty dict and the caller sends jobs unverified.
"""

from __future__ import annotations

import json
import sys
from urllib import error, request

VERDICTS = ("trusted", "unknown", "suspicious")

PROMPT_HEADER = """\
You screen internship job listings for an applicant who is a student
LOCATED IN INDIA with NO foreign work authorization. For each listing,
judge two things:

1. Legitimacy — using your knowledge of real companies and common
internship scam patterns (fee-charging "training" companies, mass-posted
identical roles, vague descriptions, unpaid roles dressed up with
certificates, fake recruiting agencies).

2. India eligibility — can this applicant realistically apply?
- "yes": job is located in India, OR explicitly remote-from-anywhere /
  worldwide, OR explicitly open to applicants in India.
- "no": requires being in-office or onsite in another country, remote but
  restricted to another country/region (e.g. "US only", "must be based in
  Chicago", "EU timezones only"), or requires another country's work
  authorization / citizenship / security clearance. Note: many US/EU
  postings tagged "remote" still say in the description that the intern
  must be located there — read carefully.
- "unclear": no location restriction stated either way.

Reply with ONLY a JSON array, one object per listing, in the same order:
[{"i": <index>, "verdict": "trusted"|"unknown"|"suspicious", "reason": "<max 12 words>", "india": "yes"|"no"|"unclear"}]

- "trusted": recognizable/established company or clearly genuine posting
- "unknown": cannot judge either way; no red flags
- "suspicious": red flags suggesting a scam or low-quality mass posting

Listings:
"""


def _format_job_line(i: int, job: dict) -> str:
    parts = [
        f"[{i}] Title: {job.get('title', '')}",
        f"Company: {job.get('company', '')}",
        f"Location: {job.get('location', '')}",
    ]
    # Description carries the location-restriction clues ("based in Chicago",
    # "US work authorization required") — send a generous slice.
    summary = (job.get("description") or job.get("role_summary") or "")[:800]
    if summary:
        parts.append(f"Description: {summary}")
    return " | ".join(parts)


def _extract_json_array(text: str):
    start = text.find("[")
    end = text.rfind("]")
    if start < 0 or end <= start:
        raise ValueError(f"no JSON array in response: {text[:200]}")
    return json.loads(text[start : end + 1])


def verify_jobs(jobs: list[dict], cfg: dict) -> dict[int, dict]:
    """Return {index: {"verdict": ..., "reason": ...}} for each job.

    On any failure, logs to stderr and returns {} so the pipeline
    continues with unverified jobs.
    """
    if not jobs or not cfg.get("enabled"):
        return {}

    base_url = cfg.get("base_url", "").rstrip("/")
    api_key = cfg.get("api_key", "")
    model = cfg.get("model", "gpt-5.5")
    if not base_url or not api_key:
        return {}

    prompt = PROMPT_HEADER + "\n".join(
        _format_job_line(i, job) for i, job in enumerate(jobs)
    )
    payload = {
        "model": model,
        "max_tokens": 300 + 100 * len(jobs),
        "messages": [{"role": "user", "content": prompt}],
    }
    req = request.Request(
        f"{base_url}/v1/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=int(cfg.get("timeout", 120))) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        text = next(
            (b.get("text", "") for b in body.get("content", []) if b.get("type") == "text"),
            "",
        )
        results = _extract_json_array(text)
        verdicts: dict[int, dict] = {}
        for item in results:
            if not isinstance(item, dict):
                continue
            i = item.get("i")
            verdict = item.get("verdict", "unknown")
            india = item.get("india", "unclear")
            if isinstance(i, int) and 0 <= i < len(jobs):
                verdicts[i] = {
                    "verdict": verdict if verdict in VERDICTS else "unknown",
                    "reason": str(item.get("reason", ""))[:120],
                    "india": india if india in ("yes", "no", "unclear") else "unclear",
                }
        return verdicts
    except (error.URLError, ValueError, KeyError, json.JSONDecodeError) as e:
        print(f"[ai_verify] verification failed, sending unverified: {e}", file=sys.stderr)
        return {}
