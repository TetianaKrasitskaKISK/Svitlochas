#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
commit=$(git rev-parse --short HEAD)
git diff --quiet HEAD -- || { echo "Commit changes before installing"; exit 1; }
host=api.tetiana-krasitska.politechlinux.webuniverseua.com
conf=/etc/nginx/sites-available/coffee-lab5.conf
sudo -v
sudo nginx -t
sudo grep -Fq "server_name $host;" "$conf"
sudo grep -q 'listen 443 ssl' "$conf"
sudo test /etc/nginx/sites-enabled/coffee-lab5.conf -ef "$conf"
if ! sudo grep -q 'location /light/' "$conf"; then
  [[ $(sudo grep -cE '^ +location / *\{' "$conf") == 1 ]] || exit 1
fi
python3 -c 'import sqlite3; assert sqlite3.sqlite_version_info >= (3,35)'
if ! dpkg -s python3-venv >/dev/null 2>&1; then
 sudo apt-get update
 sudo apt-get install -y python3-venv
fi
dir=/opt/svitlochas
sudo mkdir -p "$dir"
sudo install -m644 main.py index.html requirements.txt "$dir/"
sudo python3 -m venv "$dir/venv"
sudo "$dir/venv/bin/pip" install -q -r requirements.txt
sudo "$dir/venv/bin/python" -B -m unittest -v
if ! sudo test -s /etc/svitlochas.env; then
 sudo bash -c 'umask 077; echo LIGHT_KEYS=$(openssl rand -hex 20),$(openssl rand -hex 20) > /etc/svitlochas.env'
fi
sudo tee /etc/systemd/system/svitlochas.service >/dev/null <<EOF
[Unit]
Description=Photowalk planner
After=network.target
[Service]
DynamicUser=yes
StateDirectory=svitlochas
WorkingDirectory=$dir
EnvironmentFile=/etc/svitlochas.env
Environment=LIGHT_COMMIT=$commit
Environment=LIGHT_DB=/var/lib/svitlochas/light.db
ExecStart=$dir/venv/bin/python -B -m uvicorn main:app --host 127.0.0.1 --port 8127 --no-access-log
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable svitlochas
sudo systemctl restart svitlochas
for n in {1..12}; do
 if curl -fs http://127.0.0.1:8127/light/version | grep -q "$commit"; then break; fi
 sleep 1
done
curl -fsS http://127.0.0.1:8127/light/version | grep -F "$commit"
if ! sudo grep -q 'location /light/' "$conf"; then
 backup=/root/coffee-before-light-$(date +%s).conf
 sudo cp -a "$conf" "$backup"
 echo "Backup: $backup"
 sudo sed -i '/^ *location \/ *{/i\    location /light/ {\n        proxy_pass http://127.0.0.1:8127;\n        proxy_set_header Host $host;\n        proxy_set_header X-Forwarded-Proto $scheme;\n    }' "$conf"
 if ! sudo nginx -t || ! sudo systemctl reload nginx; then
    sudo cp -a "$backup" "$conf"
    exit 1
 fi
fi
curl -fsS "https://$host/light/version" | grep -F "$commit"
echo "https://$host/light/"
echo 'Keys: sudo cat /etc/svitlochas.env'
