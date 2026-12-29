#!/usr/bin/env bash
# 安装/更新 AkQ 仪表盘 systemd + nginx 反代（8510 → 127.0.0.1:8501）
set -euo pipefail
cd /opt/akq

mkdir -p /opt/akq/logs /opt/akq/.secrets
# nginx worker(nobody) 需能进入目录并读 htpasswd；明文密码文件仅 root
chmod 755 /opt/akq/.secrets

HTPASS=/opt/akq/.secrets/dashboard_htpasswd
PASSFILE=redacted
USER_NAME="${AKQ_DASHBOARD_USER:-akq}"
PUBLIC_HOST="${AKQ_DASHBOARD_PUBLIC_HOST:-YOUR_SERVER_HOST}"

if [[ ! -f "$HTPASS" ]]; then
  if [[ -n "${AKQ_DASHBOARD_PASSWORD:-}" ]]; then
    PASS="$AKQ_DASHBOARD_PASSWORD"
  else
    PASS="$(openssl rand -base64 18 | tr -d '/+=' | head -c 16)"
  fi
  if command -v htpasswd >/dev/null 2>&1; then
    htpasswd -bBc "$HTPASS" "$USER_NAME" "$PASS"
  else
    # openssl apr1 fallback
    HASH="$(openssl passwd -apr1 "$PASS")"
    printf '%s:%s\n' "$USER_NAME" "$HASH" >"$HTPASS"
  fi
  printf 'user=%s\npassword=%s\nurl=http://%s:8510/\n' \
    "$USER_NAME" "$PASS" "$PUBLIC_HOST" >"$PASSFILE"
  echo "Created dashboard auth → $PASSFILE"
else
  echo "Auth file exists: $HTPASS (not rotated)"
fi
chmod 644 "$HTPASS"
chmod 600 "$PASSFILE"

chmod +x /opt/akq/scripts/server_dashboard.sh /opt/akq/scripts/server_setup_dashboard.sh
cp -f /opt/akq/deploy/akq-dashboard.service /etc/systemd/system/akq-dashboard.service
systemctl daemon-reload
systemctl enable --now akq-dashboard.service
systemctl --no-pager status akq-dashboard.service | head -20 || true

NGINX_CONF_DIR=/usr/local/nginx/conf
NGINX_BIN=/usr/local/nginx/sbin/nginx
MAIN_CONF="$NGINX_CONF_DIR/nginx.conf"
INC_NAME=akq-dashboard.conf
INC_PATH="$NGINX_CONF_DIR/$INC_NAME"

if [[ -x "$NGINX_BIN" && -f "$MAIN_CONF" ]]; then
  cp -f /opt/akq/deploy/nginx-akq-dashboard.conf "$INC_PATH"
  if ! grep -q "include[[:space:]]\+$INC_NAME" "$MAIN_CONF" \
    && ! grep -q "include[[:space:]]\+.*$INC_NAME" "$MAIN_CONF"; then
    if grep -q "^http {" "$MAIN_CONF" || grep -q "^http{" "$MAIN_CONF"; then
      cp -a "$MAIN_CONF" "$MAIN_CONF.bak-akq-dashboard-$(date +%Y%m%d%H%M%S)"
      awk -v inc="$INC_NAME" '
        BEGIN{done=0}
        /^http[ ]*\{/ && !done {
          print
          print "    include       " inc ";"
          done=1
          next
        }
        {print}
      ' "$MAIN_CONF" >"$MAIN_CONF.tmp" && mv "$MAIN_CONF.tmp" "$MAIN_CONF"
      echo "Inserted include $INC_NAME into nginx.conf"
    fi
  fi

  # 公网常用已放行端口 8112；同时保留 80 路径（若安全组开放）
  python3 - <<'PY'
from pathlib import Path

p = Path("/usr/local/nginx/conf/nginx.conf")
text = p.read_text(encoding="utf-8", errors="replace")
changed = False

def ensure_location(text: str, listen_needle: str, loc_marker: str, block: str) -> tuple[str, bool]:
    idx = text.find(listen_needle)
    if idx < 0:
        return text, False
    # 在该 listen 到下一个 listen 之间检查是否已有 /akq/
    nxt = text.find("listen", idx + len(listen_needle))
    chunk = text[idx:nxt] if nxt > idx else text[idx:]
    if "location /akq/" in chunk:
        return text, False
    pos = text.find(loc_marker, idx)
    if pos < 0:
        return text, False
    return text[:pos] + block + text[pos:], True

block_8112 = """
                location /akq/ {
            auth_basic "AkQ Dashboard";
            auth_basic_user_file /opt/akq/.secrets/dashboard_htpasswd;
            proxy_pass http://127.0.0.1:8501/akq/;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_read_timeout 86400s;
            proxy_buffering off;
            client_max_body_size 32m;
                }

"""
block_80 = """
        location /akq/ {
            auth_basic "AkQ Dashboard";
            auth_basic_user_file /opt/akq/.secrets/dashboard_htpasswd;
            proxy_pass http://127.0.0.1:8501/akq/;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_read_timeout 86400s;
            proxy_buffering off;
            client_max_body_size 32m;
        }

"""
text2, c1 = ensure_location(
    text,
    "listen       8112;",
    "location / {\n            root  /home/Code2Code/nginx/html;",
    block_8112,
)
text3, c2 = ensure_location(
    text2,
    "listen       80;",
    "location / {\n            root   html;",
    block_80,
)
if c1 or c2:
    bak = Path("/usr/local/nginx/conf/nginx.conf.bak-akq-loc")
    bak.write_text(text, encoding="utf-8")
    p.write_text(text3, encoding="utf-8")
    print("updated nginx locations:", "8112" if c1 else "", "80" if c2 else "")
else:
    print("location /akq/ already present on target servers")
PY

  "$NGINX_BIN" -t
  "$NGINX_BIN" -s reload
  echo "nginx reloaded; URL http://${PUBLIC_HOST}:8112/akq/"
else
  echo "WARN: nginx not found at $NGINX_BIN; dashboard only on 127.0.0.1:8501"
  echo "Use: ssh -L 8501:127.0.0.1:8501 akq  then open http://127.0.0.1:8501/akq/"
fi

if [[ -f "$PASSFILE" ]]; then
  PASS_KEEP="$(awk -F= '/^password=/{print $2}' "$PASSFILE")"
  printf 'user=%s\npassword=%s\nurl=http://%s:8112/akq/\nssh_tunnel=ssh -L 8501:127.0.0.1:8501 akq then http://127.0.0.1:8501/akq/\n' \
    "$USER_NAME" "$PASS_KEEP" "$PUBLIC_HOST" >"$PASSFILE"
  chmod 600 "$PASSFILE"
fi

systemctl restart akq-dashboard.service || true
sleep 2
systemctl --no-pager status akq-dashboard.service | head -12 || true

echo "DASHBOARD_SETUP_OK"
[[ -f "$PASSFILE" ]] && cat "$PASSFILE" || true
