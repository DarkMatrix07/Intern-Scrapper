"""Run linkedin_cron and push any new jobs to a Telegram chat.

Designed to be invoked on a schedule (hourly cron). Reads bot token and chat ID
from telegram.json next to this script. Silent on empty unless
send_heartbeat_on_empty is true.
"""

from __future__ import annotations

import html
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib import error, parse, request

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))
from ai_verify import verify_jobs  # noqa: E402
from linkedin_cron import mark_jobs_seen  # noqa: E402
CONFIG_PATH = BASE_DIR / "telegram.json"
CRON_SCRIPT = BASE_DIR / "linkedin_cron.py"
ALL_INTERNSHIPS_PATH = BASE_DIR / "all_internships.json"


def load_config() -> dict:
    """Load telegram.json, with TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID env overrides."""
    cfg: dict = {}
    if CONFIG_PATH.exists():
        with CONFIG_PATH.open("r", encoding="utf-8") as f:
            cfg = json.load(f)
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        cfg["bot_token"] = os.environ["TELEGRAM_BOT_TOKEN"]
    if os.environ.get("TELEGRAM_CHAT_ID"):
        cfg["chat_id"] = os.environ["TELEGRAM_CHAT_ID"]
    if not cfg.get("bot_token") or not cfg.get("chat_id"):
        raise RuntimeError(
            "Telegram credentials missing: set bot_token/chat_id in telegram.json "
            "or TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID env vars"
        )
    return cfg


def _post_telegram(url: str, payload: bytes) -> tuple[bool, str]:
    req = request.Request(url, data=payload, method="POST")
    try:
        with request.urlopen(req, timeout=20) as resp:
            return True, resp.read().decode("utf-8", errors="replace")
    except error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', errors='replace')}"
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def telegram_send(bot_token: str, chat_id: str, text: str) -> tuple[bool, str]:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    ok, body = _post_telegram(url, payload)
    if not ok and "HTTP 429" in body:
        # Respect Telegram's flood control and retry once.
        retry_after = 5
        try:
            retry_after = int(
                json.loads(body.split(":", 1)[1])["parameters"]["retry_after"]
            )
        except Exception:  # noqa: BLE001
            pass
        time.sleep(retry_after + 1)
        ok, body = _post_telegram(url, payload)
    return ok, body


def run_cron() -> dict:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    # --no-mark-seen: seen-marking happens here, only for jobs actually sent,
    # so jobs cut by the per-run cap resurface on the next run.
    proc = subprocess.run(
        [sys.executable, str(CRON_SCRIPT), "run", "--no-mark-seen"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=3600,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"linkedin_cron failed (exit {proc.returncode}): {proc.stderr[:500]}")
    # The script prints a single JSON document; locate the first '{'.
    out = proc.stdout
    start = out.find("{")
    if start < 0:
        raise RuntimeError(f"no JSON in cron output: {out[:500]}")
    return json.loads(out[start:])


def fmt_job(job: dict, n: int) -> str:
    title = html.escape(job.get("title") or "(no title)")
    company = html.escape(job.get("company") or "")
    location = html.escape(job.get("location") or "")
    posted = html.escape(job.get("posted_date") or "")
    emp_type = html.escape(job.get("employment_type") or "")
    exp_level = html.escape(job.get("experience_level") or "")
    tech = html.escape(job.get("tech_stack") or "")
    url = job.get("url") or ""
    flag_line = ""
    if job.get("ai_verdict") == "suspicious" and job.get("ai_reason"):
        flag_line = f"⚠️ {html.escape(job['ai_reason'])}"
    lines = [
        f"<b>{n}) {title}</b>" + (f" — {company}" if company else ""),
        f"📍 {location}" if location else "",
        f"💼 {emp_type} · {exp_level}".strip(" ·"),
        f"🗓 {posted}" if posted else "",
        f"🧰 {tech}" if tech else "",
        flag_line,
    ]
    body = "\n".join(line for line in lines if line)
    if url:
        body += f"\n🔗 <a href=\"{html.escape(url, quote=True)}\">Apply</a>"
    return body


# Non-tech roles that broad boolean searches drag in via description matches.
DEFAULT_TITLE_EXCLUDE = [
    "marketing",
    "sales",
    "seo",
    "social media",
    "human resources",
    "recruit",
    "accounting",
    "investment banking",
    "business development",
    "customer care",
    "customer support",
    "content writer",
    "journalist",
    "graphic design",
]


def title_matches(job: dict, required_terms: list[str], excluded_terms: list[str]) -> bool:
    """Keep jobs whose title contains a required term and no excluded term."""
    title = (job.get("title") or "").lower()
    if required_terms and not any(term.lower() in title for term in required_terms):
        return False
    return not any(term.lower() in title for term in excluded_terms)


def collect_new_jobs(result: dict) -> list[tuple[str, dict]]:
    """Return [(profile_id, job)] for every newly seen job across profiles.

    linkedin_cron emits a flat top-level `new_jobs` array; each job carries a
    `search_profile` field identifying which profile surfaced it.
    """
    out: list[tuple[str, dict]] = []
    for job in result.get("new_jobs") or []:
        if not isinstance(job, dict):
            continue
        pid = job.get("search_profile") or "unknown-profile"
        out.append((pid, job))
    return out


def load_all_internships() -> dict:
    if not ALL_INTERNSHIPS_PATH.exists():
        return {"jobs": []}
    try:
        with ALL_INTERNSHIPS_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {"jobs": []}
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        return {"jobs": []}
    return data


def job_key(job: dict) -> str:
    raw_id = str(job.get("job_id") or "").strip()
    if raw_id:
        return f"id:{raw_id}"
    title = (job.get("title") or "").strip().lower()
    company = (job.get("company") or "").strip().lower()
    location = (job.get("location") or "").strip().lower()
    url = (job.get("url") or "").strip().lower()
    return f"fallback:{title}|{company}|{location}|{url}"


def filter_unarchived_jobs(jobs: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """Drop jobs already in the archive. Read-only — nothing is written."""
    archive = load_all_internships()
    seen_keys = {job_key(j) for j in archive["jobs"] if isinstance(j, dict)}
    fresh: list[tuple[str, dict]] = []
    for profile_id, job in jobs:
        key = job_key(job)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        fresh.append((profile_id, job))
    return fresh


def archive_jobs(jobs: list[tuple[str, dict]]) -> int:
    """Append jobs to the archive. Call only with jobs actually delivered."""
    archive = load_all_internships()
    stored_jobs = archive["jobs"]
    seen_keys = {job_key(j) for j in stored_jobs if isinstance(j, dict)}
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    for profile_id, job in jobs:
        key = job_key(job)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        archived_job = dict(job)
        archived_job.setdefault("search_profile", profile_id)
        archived_job["first_seen_at"] = now
        stored_jobs.append(archived_job)

    archive["jobs"] = stored_jobs
    archive["updated_at"] = now
    archive["total_jobs"] = len(stored_jobs)
    with ALL_INTERNSHIPS_PATH.open("w", encoding="utf-8") as f:
        json.dump(archive, f, indent=2, ensure_ascii=False)

    return len(stored_jobs)


def main() -> int:
    cfg = load_config()
    bot_token = cfg["bot_token"]
    chat_id = str(cfg["chat_id"])
    max_per_run = int(cfg.get("max_jobs_per_run", 30))
    heartbeat = bool(cfg.get("send_heartbeat_on_empty", False))

    try:
        result = run_cron()
    except Exception as e:  # noqa: BLE001
        telegram_send(bot_token, chat_id, f"⚠️ <b>LinkedIn Jobs error</b>\n<pre>{html.escape(str(e))}</pre>")
        return 1

    # Block detector: profiles ran but nothing came back at all — likely the
    # VPS IP is being rate limited / blocked by LinkedIn.
    if result.get("profiles_run", 0) > 0 and result.get("total_scraped", 0) == 0:
        telegram_send(
            bot_token,
            chat_id,
            "⚠️ <b>LinkedIn Jobs warning</b>\nAll profiles returned 0 scraped jobs. "
            "The server IP may be rate limited or blocked by LinkedIn.",
        )

    scraped_new_jobs = collect_new_jobs(result)
    title_terms = cfg.get("title_must_contain", ["intern"])
    title_exclude = cfg.get("title_exclude", DEFAULT_TITLE_EXCLUDE)
    skipped_by_title = [
        (pid, job)
        for pid, job in scraped_new_jobs
        if not title_matches(job, title_terms, title_exclude)
    ]
    scraped_new_jobs = [
        (pid, job)
        for pid, job in scraped_new_jobs
        if title_matches(job, title_terms, title_exclude)
    ]

    # Title-rejected jobs are junk — mark seen so they don't rescrape daily.
    if skipped_by_title:
        mark_jobs_seen([j["job_id"] for _, j in skipped_by_title if j.get("job_id")])

    new_jobs = filter_unarchived_jobs(scraped_new_jobs)
    if not new_jobs:
        if heartbeat:
            telegram_send(bot_token, chat_id, "✅ LinkedIn Jobs ran. No new postings.")
        print(
            json.dumps(
                {
                    "sent": 0,
                    "new_jobs": 0,
                    "scraped_new_jobs": len(scraped_new_jobs),
                    "total_archived": len(load_all_internships()["jobs"]),
                }
            )
        )
        return 0

    # Cap total notifications per run to avoid blasting on first runs.
    if len(new_jobs) > max_per_run:
        truncated = len(new_jobs) - max_per_run
        new_jobs = new_jobs[:max_per_run]
    else:
        truncated = 0

    # Persist only what we actually deliver — capped jobs stay unmarked and
    # unarchived, so they genuinely resurface on the next run.
    total_archived = archive_jobs(new_jobs)
    mark_jobs_seen([j["job_id"] for _, j in new_jobs if j.get("job_id")])

    # AI screening (legitimacy + India eligibility) — one batched call;
    # fails open to unverified.
    ai_cfg = cfg.get("ai_verify", {})
    verdicts = verify_jobs([job for _, job in new_jobs], ai_cfg)
    for idx, (_, job) in enumerate(new_jobs):
        if idx in verdicts:
            job["ai_verdict"] = verdicts[idx]["verdict"]
            job["ai_reason"] = verdicts[idx]["reason"]
            job["ai_india"] = verdicts[idx].get("india", "unclear")

    # Hide jobs the applicant can't apply to from India (e.g. "remote" tags
    # on postings that require being onsite/authorized in another country).
    hidden_not_india: list[dict] = []
    if ai_cfg.get("filter_non_india", True) and verdicts:
        kept: list[tuple[str, dict]] = []
        for pid, job in new_jobs:
            if job.get("ai_india") == "no":
                hidden_not_india.append(job)
            else:
                kept.append((pid, job))
        new_jobs = kept

    # Group new jobs by AI verdict: verified first, then unknown, then suspicious.
    verdict_groups = [
        ("trusted", "✅ <b>Verified Companies</b>"),
        ("unknown", "❓ <b>Unverified Companies</b>"),
        ("suspicious", "🚨 <b>Suspicious Companies</b>"),
    ]
    by_verdict: dict[str, list[dict]] = {}
    for _, job in new_jobs:
        by_verdict.setdefault(job.get("ai_verdict") or "unknown", []).append(job)

    # Batch jobs per message: capped by max_jobs_per_message and by character
    # length (Telegram hard limit is 4096 chars) to stay under flood control.
    msg_limit = 3800
    max_per_msg = int(cfg.get("max_jobs_per_message", 5))
    sent = 0
    for verdict, header_label in verdict_groups:
        jobs = by_verdict.get(verdict)
        if not jobs:
            continue
        header = f"{header_label} ({len(jobs)})"
        chunks: list[str] = []
        current = header
        jobs_in_chunk = 0
        for n, job in enumerate(jobs, start=1):
            text = fmt_job(job, n)
            if jobs_in_chunk >= max_per_msg or len(current) + len(text) + 4 > msg_limit:
                chunks.append(current)
                current = text
                jobs_in_chunk = 1
            else:
                current += f"\n\n{text}"
                jobs_in_chunk += 1
        chunks.append(current)

        for chunk in chunks:
            ok, body = telegram_send(bot_token, chat_id, chunk)
            if ok:
                sent += 1
            else:
                # Surface API errors but keep going.
                telegram_send(
                    bot_token,
                    chat_id,
                    f"⚠️ send failed for group <code>{verdict}</code>\n<pre>{html.escape(body[:300])}</pre>",
                )
            time.sleep(1.2)

    if hidden_not_india:
        names = ", ".join(
            html.escape(f"{j.get('title', '?')} @ {j.get('company', '?')}")
            for j in hidden_not_india[:10]
        )
        more = len(hidden_not_india) - 10
        telegram_send(
            bot_token,
            chat_id,
            f"⛔ <i>{len(hidden_not_india)} job(s) hidden — not applicable from India:</i>\n{names}"
            + (f"\n<i>…and {more} more</i>" if more > 0 else ""),
        )

    if truncated:
        telegram_send(
            bot_token,
            chat_id,
            f"… <i>{truncated} more new jobs not shown (capped at {max_per_run}). Will resurface on the next runs.</i>",
        )

    print(
        json.dumps(
            {
                "sent_messages": sent,
                "new_jobs": len(new_jobs),
                "scraped_new_jobs": len(scraped_new_jobs),
                "skipped_by_title": len(skipped_by_title),
                "hidden_not_india": len(hidden_not_india),
                "truncated": truncated,
                "total_archived": total_archived,
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
