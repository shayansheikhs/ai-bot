#!/usr/bin/env bash
set -euo pipefail

# Gold Quant Desk v4.1 - Ubuntu 22.04 / 24.04 Linux Cloud VPS Installer (24/7 systemd)
# Run as root (sudo bash deploy/linux_vps/setup_vps.sh) inside the unpacked project directory.

APP_DIR="/opt/gold-desk"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

echo "=== [1/6] Installing OS packages ==="
apt-get update -y
apt-get install -y python3 python3-venv python3-pip ufw curl

if ! id -u goldbot >/dev/null 2>&1; then
  useradd --system --create-home --shell /usr/sbin/nologin goldbot
fi

echo "=== [2/6] Syncing project to ${APP_DIR} ==="
mkdir -p "${APP_DIR}"
cp -a "${SRC_DIR}/gold-fix" "${APP_DIR}/"
cp -a "${SRC_DIR}/deploy" "${APP_DIR}/"

echo "=== [3/6] Creating Python venv & installing Linux dependencies ==="
python3 -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install --upgrade pip
"${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/deploy/linux_vps/requirements-linux.txt"

ENV_FILE="${APP_DIR}/gold-fix/.env"
if [ ! -f "${ENV_FILE}" ]; then
  cp "${APP_DIR}/gold-fix/.env.example" "${ENV_FILE}"
  echo "[INFO] Created ${ENV_FILE} from .env.example — fill GOLD_DESK_AUTH_USER/PASS & WHATSAPP_* before exposing externally."
fi
chmod 600 "${ENV_FILE}"
chown -R goldbot:goldbot "${APP_DIR}"

echo "=== [4/6] Installing systemd 24/7 auto-restart services ==="
cp "${APP_DIR}/deploy/linux_vps/gold-desk.service" /etc/systemd/system/gold-desk.service
cp "${APP_DIR}/deploy/linux_vps/gold-scanner.service" /etc/systemd/system/gold-scanner.service
systemctl daemon-reload
systemctl enable gold-desk.service gold-scanner.service
systemctl restart gold-desk.service gold-scanner.service

echo "=== [5/6] Configuring UFW firewall (SSH 22 + HTTPS 443 only; 5045 stays internal) ==="
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

echo "=== [6/6] Verifying local health ==="
sleep 4
curl -sf http://127.0.0.1:5045/api/healthz && echo ""
systemctl --no-pager --full status gold-desk.service gold-scanner.service || true

echo ""
echo "SETUP COMPLETE!"
echo "Next:"
echo "  1. Edit ${ENV_FILE} to set GOLD_DESK_AUTH_USER, GOLD_DESK_AUTH_PASS (>=8 chars), and WHATSAPP_* credentials."
echo "  2. Run: sudo systemctl restart gold-desk gold-scanner"
echo "  3. Test WhatsApp alert: ${APP_DIR}/.venv/bin/python ${APP_DIR}/gold-fix/alerts_whatsapp.py --test"
echo "  4. For private access without a domain: install Tailscale and run 'sudo tailscale serve --bg 5045'"
