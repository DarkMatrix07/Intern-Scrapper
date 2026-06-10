# VPS Deployment

Daily internship report at **5:00 AM IST** (23:30 UTC) via systemd timer → Telegram.

## One-time setup

1. Copy the project to the VPS (from your local machine):

   ```bash
   scp -r "Internship Scrapper" user@your-vps:~/internship-scraper
   ```

2. On the VPS, run the deploy script:

   ```bash
   cd ~/internship-scraper
   sudo bash deploy.sh
   ```

   This creates a `scraper` system user, installs everything to
   `/opt/internship-scraper` with a venv, locks down secrets to mode 600,
   and enables the systemd timer.

3. Add Telegram credentials (either option):

   - **telegram.json** (already in the project if you copied it):

     ```json
     {
       "bot_token": "123456:ABC...",
       "chat_id": "123456789",
       "max_jobs_per_run": 30,
       "send_heartbeat_on_empty": true,
       "title_must_contain": ["intern"],
       "ai_verify": {
         "enabled": true,
         "base_url": "http://<your-llm-endpoint>",
         "api_key": "<key>",
         "model": "gpt-5.5",
         "timeout": 120
       }
     }
     ```

   `ai_verify` is optional — it screens each day's jobs for company
   legitimacy via one batched LLM call and tags each Telegram message
   with ✅ trusted / ❓ unknown / 🚨 suspicious. If the endpoint is down,
   jobs are sent unverified (fail-open).

   - **telegram.env** (picked up by the service automatically):

     ```
     TELEGRAM_BOT_TOKEN=123456:ABC...
     TELEGRAM_CHAT_ID=123456789
     ```

4. Test run — this also reveals immediately whether LinkedIn blocks the
   VPS IP (you'd get the "0 scraped jobs" warning on Telegram):

   ```bash
   sudo systemctl start internship-scraper.service
   journalctl -u internship-scraper.service -f
   ```

## Config notes

- `send_heartbeat_on_empty: true` is recommended on a server — a daily
  "ran, nothing new" ping is how you know it's alive.
- `title_must_contain` filters out non-internship postings that LinkedIn
  returns despite the internship filter. Set to `[]` to disable.
- `title_exclude` drops non-tech roles (marketing, sales, HR, etc.) that
  broad boolean searches match via descriptions. Defaults are built in;
  override with your own list in telegram.json if needed.
- Search profiles live in `search_profiles.json`; manage them with
  `python linkedin_cron.py list|add|remove|...`.

## Operations

```bash
systemctl list-timers internship-scraper.timer   # next run time
sudo systemctl start internship-scraper.service  # run now
journalctl -u internship-scraper.service -n 100  # recent logs
```

## Updating

Re-run `sudo bash deploy.sh` after pulling/copying new code. State files
(`seen_jobs.json`, `all_internships.json`) on the server are preserved
only if you exclude them from the copy — they are gitignored, so a
`git pull` based flow never touches them.
