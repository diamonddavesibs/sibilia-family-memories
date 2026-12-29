#!/bin/bash
# One-time setup on DS-SERVER:  sudo bash install.sh
# Does not touch the website, its container, or the tunnel. Safe to run again.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Please run this with sudo."; exit 1; }
[ "$(hostname)" = ds-server ] || { echo "This is $(hostname), not ds-server. Nothing was changed."; exit 1; }
cd "$(dirname "$0")"
owner="${SUDO_USER:-david}"
install -d -m 755 /usr/local/lib/sibilia-stats
install -m 644 visitor_stats.py geo.csv.gz /usr/local/lib/sibilia-stats/
install -d -m 750 -o root -g "$(id -gn "$owner")" /var/lib/sibilia-stats

cat > /etc/systemd/system/sibilia-stats.service <<'UNIT'
[Unit]
Description=Update the private sibilia.us visitor stats page
After=docker.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I /usr/local/lib/sibilia-stats/visitor_stats.py
UNIT
cat > /etc/systemd/system/sibilia-stats.timer <<'UNIT'
[Unit]
Description=Update the sibilia.us visitor stats page every 15 minutes

[Timer]
OnCalendar=*:0/15
Persistent=true

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl start sibilia-stats.service
systemctl enable --now sibilia-stats.timer
journalctl -u sibilia-stats.service -n 3 --no-pager -o cat
ls -l /var/lib/sibilia-stats
echo "STATS READY"
