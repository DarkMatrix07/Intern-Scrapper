# Intern Scrapper

Daily LinkedIn internship scraper for fresher engineering roles. It searches configured internship profiles, filters noisy results, deduplicates jobs, screens companies with an Anthropic-compatible AI endpoint, and sends grouped Telegram alerts.

## What It Does

- Scrapes LinkedIn public job search results without requiring LinkedIn login.
- Runs daily at 5:00 AM IST on a VPS with a systemd timer.
- Searches software, backend, full-stack, AI, ML, data, cloud, GenAI, web, and India-focused internship profiles.
- Filters out non-internship and non-tech roles such as marketing, sales, HR, content, and support.
- Stores delivered jobs in `all_internships.json` so the same job is not sent again.
- Tracks seen LinkedIn job IDs in `seen_jobs.json` with 30-day pruning.
- Uses AI verification to group results as trusted, unknown, or suspicious.
- Sends Telegram messages in batches with direct apply links.

## Repository Layout

| File | Purpose |
| --- | --- |
| `linkedin_scraper.py` | LinkedIn public job scraper and detail parser |
| `linkedin_cron.py` | Runs all search profiles, deduplicates, and updates seen jobs |
| `telegram_notify.py` | Main scheduled entrypoint that sends Telegram alerts |
| `ai_verify.py` | AI-based company legitimacy screening |
| `search_profiles.json` | Enabled internship search profiles |
| `geo_ids.json` | LinkedIn geo IDs for supported locations |
| `deploy.sh` | VPS deployment script |
| `internship-scraper.service` | systemd oneshot service |
| `internship-scraper.timer` | daily 5:00 AM IST timer |
| `config.example.json` | Optional scraper defaults template |
| `requirements.txt` | Python dependencies |

## Requirements

- Python 3.9+
- Linux VPS with systemd for deployment
- Telegram bot token and chat ID
- Optional AI verification endpoint compatible with Anthropic Messages API

Install dependencies locally:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

## Configuration

Create `telegram.json` locally or on the VPS. This file is ignored by git because it contains secrets.

```json
{
  "bot_token": "123456:ABC...",
  "chat_id": "123456789",
  "max_jobs_per_message": 5,
  "max_jobs_per_run": 30,
  "send_heartbeat_on_empty": true,
  "title_must_contain": ["intern"],
  "ai_verify": {
    "enabled": true,
    "base_url": "http://your-api-host:3000",
    "api_key": "your-api-key",
    "model": "gpt-5.5",
    "timeout": 120
  }
}
```

You can also put Telegram credentials in `/opt/internship-scraper/telegram.env`:

```env
TELEGRAM_BOT_TOKEN=123456:ABC...
TELEGRAM_CHAT_ID=123456789
```

`telegram.json` is still useful for non-secret settings like `max_jobs_per_run`, title filters, and AI verification.

## Search Profiles

Profiles live in `search_profiles.json`. Each profile controls keywords, location, LinkedIn filters, and page count.

Important LinkedIn filter codes:

| Field | Example | Meaning |
| --- | --- | --- |
| `experience` | `1,2` | Internship and entry-level |
| `remote` | `2` | Remote |
| `job_type` | `I` | Internship |
| `date_posted` | `r86400` | Last 24 hours |
| `max_pages` | `3` | Up to roughly 75 results |

List profiles:

```bash
python linkedin_cron.py list
```

Run all enabled profiles:

```bash
python linkedin_cron.py run
```

Run one profile:

```bash
python linkedin_cron.py run --profile swe-intern-remote
```

## Local Test

Compile check:

```bash
python -m py_compile ai_verify.py linkedin_scraper.py linkedin_cron.py telegram_notify.py
```

Run the notifier manually:

```bash
python telegram_notify.py
```

This can send real Telegram messages, so use it intentionally.

## VPS Deployment

Copy the project to your VPS, then run:

```bash
sudo bash deploy.sh
```

The deploy script:

- Installs the app to `/opt/internship-scraper`.
- Creates an unprivileged `scraper` user.
- Creates or reuses `/opt/internship-scraper/.venv`.
- Installs Python requirements.
- Installs the systemd service and timer.
- Enables the daily timer.
- Preserves server-side `seen_jobs.json` and `all_internships.json` on redeploy.

Check timer:

```bash
systemctl list-timers internship-scraper.timer
systemctl status internship-scraper.timer
```

Run immediately:

```bash
sudo systemctl start internship-scraper.service
```

View logs:

```bash
journalctl -u internship-scraper.service -n 100 --no-pager
journalctl -u internship-scraper.service -f
```

## Schedule

The timer runs daily at:

```text
23:30 UTC
5:00 AM IST
```

`RandomizedDelaySec=120` allows systemd to delay the run by up to 2 minutes.

## Deduplication

Two files handle deduplication and history:

- `seen_jobs.json`: LinkedIn job IDs seen recently, pruned after 30 days.
- `all_internships.json`: jobs actually delivered to Telegram.

The notifier caps messages with `max_jobs_per_run`. Jobs beyond the cap are not archived, so they can resurface on later runs.

## Telegram Output

Jobs are grouped by AI verdict:

- Verified Companies
- Unverified Companies
- Suspicious Companies

Each message includes:

- Title and company
- Location
- Employment type and level
- Posted date
- Detected tech stack
- Direct apply link
- AI warning reason when suspicious

## Secrets And State

The following files are intentionally ignored:

```text
telegram.json
telegram.env
config.json
seen_jobs.json
all_internships.json
*.log
.venv/
__pycache__/
```

Do not commit real bot tokens, chat IDs, or API keys.

## Disclaimer

This project uses LinkedIn public job pages and should be run responsibly with conservative rate limits. LinkedIn can change markup, rate-limit requests, or block server IPs at any time.
