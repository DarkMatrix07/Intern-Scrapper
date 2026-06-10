#!/usr/bin/env bash
# Deploy the internship scraper to /opt/internship-scraper on a systemd-based VPS.
# Run from the project directory: sudo bash deploy.sh
set -euo pipefail

APP_DIR=/opt/internship-scraper
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo: sudo bash deploy.sh" >&2
  exit 1
fi

# Dedicated unprivileged user
id -u scraper >/dev/null 2>&1 || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin scraper

mkdir -p "$APP_DIR"
# State files are excluded so re-deploys never clobber server-side history.
rsync -a \
  --exclude '.venv' \
  --exclude '__pycache__' \
  --exclude '*.log' \
  --exclude '.git' \
  --exclude 'seen_jobs.json' \
  --exclude 'all_internships.json' \
  "$SRC_DIR/" "$APP_DIR/"

# Python venv + deps
if [[ ! -d "$APP_DIR/.venv" ]]; then
  python3 -m venv "$APP_DIR/.venv"
fi
"$APP_DIR/.venv/bin/pip" install --upgrade pip -q
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt" -q

# Permissions: secrets readable only by the scraper user
chown -R scraper:scraper "$APP_DIR"
for secret in telegram.json telegram.env; do
  [[ -f "$APP_DIR/$secret" ]] && chmod 600 "$APP_DIR/$secret"
done

# systemd units
cp "$APP_DIR/internship-scraper.service" "$APP_DIR/internship-scraper.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now internship-scraper.timer

echo
echo "Deployed. Next steps:"
echo "  1. Put credentials in $APP_DIR/telegram.json (or telegram.env) if not already there."
echo "  2. Test run:    sudo systemctl start internship-scraper.service"
echo "  3. Watch logs:  journalctl -u internship-scraper.service -f"
echo "  4. Timer state: systemctl list-timers internship-scraper.timer"
