# Running Meshradar on a Linux server

So a phone can reach it at home or away. These are the same units the author runs on Ubuntu 24.04.5 LTS with Python 3.12, Caddy and Tailscale (paths and user changed).

```bash
sudo useradd -r -m -d /opt/meshradar meshradar
sudo -u meshradar git clone https://github.com/xak1234/Meshradar /opt/meshradar
cd /opt/meshradar
sudo -u meshradar python3 -m venv .venv
sudo -u meshradar .venv/bin/pip install meshtastic
sudo -u meshradar cp deploy/linux/config.example.json config.json   # edit: radio address, home, access_key, host name
sudo chmod 600 config.json
sudo cp deploy/linux/meshradar*.service deploy/linux/meshradar-watchdog.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now meshradar meshradar-watchdog.timer
```

Then add `Caddyfile.example` to your Caddy config (HTTPS in front, LAN and VPN only) and open the
console at that name. For alerts, copy `alert.sh.example` to `/opt/meshradar/alert.sh`, make it
executable, and point `alert_command` at it.

Only one program can hold the radio's API at a time, so stop any other copy of the console first.

Phone: install the APK from [Releases](https://github.com/xak1234/Meshradar/releases) and enter the
console address and access key. Away from home the phone needs the VPN (for example Tailscale).
