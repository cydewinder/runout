#!/usr/bin/env bash
# Installs or updates everything on one Ubuntu 24.04 instance.
# Run it again after every "git pull"; it keeps existing data and secrets.
#
#   sudo bash /opt/runout/deploy/setup.sh                    # uses <public-ip>.sslip.io
#   sudo bash /opt/runout/deploy/setup.sh shop.example.com   # uses your own domain
set -euo pipefail

APP=/opt/runout
DATA=/var/lib/runout
ENV_FILE=/etc/runout/runout.env

[[ $EUID -eq 0 ]] || { echo "Run this with sudo." >&2; exit 1; }
[[ "$(cd "$(dirname "$0")/.." && pwd)" == "$APP" ]] || { echo "Clone the repo to $APP first." >&2; exit 1; }

DOMAIN="${1:-}"
if [[ -z "$DOMAIN" ]]; then
  IMDS=http://169.254.169.254/latest
  TOKEN=$(curl -sfm 5 -X PUT "$IMDS/api/token" -H "X-aws-ec2-metadata-token-ttl-seconds: 60") || true
  IP=$(curl -sfm 5 -H "X-aws-ec2-metadata-token: ${TOKEN:-}" "$IMDS/meta-data/public-ipv4") || true
  [[ -n "${IP:-}" ]] || { echo "No public IP found. Attach an Elastic IP or pass a domain." >&2; exit 1; }
  DOMAIN="${IP//./-}.sslip.io"
fi
[[ "$DOMAIN" =~ ^[a-zA-Z0-9.-]+$ ]] || { echo "Invalid domain: $DOMAIN" >&2; exit 1; }

echo "==> Swap (small instances run short of memory)"
if [[ ! -f /swapfile ]]; then
  fallocate -l 1G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  echo "/swapfile none swap sw 0 0" >> /etc/fstab
  swapon /swapfile
fi

echo "==> Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq python3-venv postgresql caddy

echo "==> App user, folders and secrets"
id runout &>/dev/null || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin runout
install -d -m 755 "$DATA" "$DATA/static"
install -d -m 755 -o runout -g runout "$DATA/media"
install -d -m 700 /etc/runout
if [[ ! -f "$ENV_FILE" ]]; then
  (
    umask 077
    cat > "$ENV_FILE" <<EOF
SECRET_KEY=$(openssl rand -hex 32)
DB_HOST=127.0.0.1
DB_NAME=runout
DB_USER=runout
DB_PASSWORD=$(openssl rand -hex 24)
STATIC_ROOT=$DATA/static
MEDIA_ROOT=$DATA/media
EOF
  )
fi
sed -i '/^ALLOWED_HOSTS=/d' "$ENV_FILE"
echo "ALLOWED_HOSTS=$DOMAIN" >> "$ENV_FILE"
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

echo "==> Database"
psql_admin() { (cd / && runuser -u postgres -- psql -v ON_ERROR_STOP=1 -qtA "$@"); }
if [[ -z "$(psql_admin -c "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'")" ]]; then
  psql_admin <<< "CREATE ROLE $DB_USER LOGIN PASSWORD '$DB_PASSWORD';"
fi
if [[ -z "$(psql_admin -c "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'")" ]]; then
  psql_admin -c "CREATE DATABASE $DB_NAME OWNER $DB_USER"
fi

echo "==> Application"
[[ -d "$APP/.venv" ]] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --disable-pip-version-check -r "$APP/requirements.txt"

cat > /usr/local/sbin/runout-manage <<'EOF'
#!/usr/bin/env bash
# Runs a Django management command with the production settings, as the app user.
set -euo pipefail
set -a; . /etc/runout/runout.env; set +a
cd /opt/runout
exec runuser -u runout -- .venv/bin/python manage.py "$@"
EOF
chmod 700 /usr/local/sbin/runout-manage

runout-manage migrate --noinput
runout-manage seed
# Static files are written by root, so the app process cannot change them.
(cd "$APP" && .venv/bin/python manage.py collectstatic --noinput --verbosity 0)

echo "==> Services"
install -m 644 "$APP/deploy/runout.service" /etc/systemd/system/runout.service
sed "s/__DOMAIN__/$DOMAIN/" "$APP/deploy/Caddyfile" > /etc/caddy/Caddyfile
systemctl daemon-reload
systemctl enable -q runout caddy postgresql
systemctl restart runout
systemctl reload-or-restart caddy

for _ in {1..20}; do
  if curl -sfo /dev/null -H "Host: $DOMAIN" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/; then
    echo
    echo "Done: https://$DOMAIN"
    echo "The first visit can take a minute while Caddy gets a certificate."
    exit 0
  fi
  sleep 1
done
echo "The app did not start. See: journalctl -u runout -n 50" >&2
exit 1
