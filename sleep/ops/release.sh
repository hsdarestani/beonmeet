#!/bin/bash
# Called only by the sleep workflow. Rollback swaps the original site back into place.
set -Eeuo pipefail
umask 022
base=/opt/khaaban
web=/var/www/sleep.smarbiz.sbs
conf=/etc/nginx/conf.d/sleep.smarbiz.sbs.conf
id=$1
[[ "$id" =~ ^[a-f0-9]{40}$ ]]
new="$base/releases/$id"
snap="$base/snapshots/$id"
data=/var/lib/khaaban
exec 8>"$base/deploy.lock"
flock -w 60 8
cd "$new"
exchange() {
  python3 - "$1" "$2" <<'PY'
import os,sys,ctypes
lib=ctypes.CDLL(None,use_errno=True)
if lib.renameat2(-100,os.fsencode(sys.argv[1]),-100,os.fsencode(sys.argv[2]),2):
 raise OSError(ctypes.get_errno(),os.strerror(ctypes.get_errno()))
PY
}
undo() {
  set +e
  trap - ERR
  if [ "$(readlink "$web" || true)" = "$new/public" ] && [ -e "$snap/previous" ]; then exchange "$web" "$snap/previous"; fi
  if [ -e "$snap/old-target" ]; then
    ln -sfn "$(cat "$snap/old-target")" "$base/current"
    systemctl restart khaaban.service
  else
    systemctl disable --now khaaban-backup.timer khaaban.service || true
    if [ "$(readlink "$base/current")" = "$new" ];then unlink "$base/current";fi
  fi
  if ! cmp -s "$snap/site.conf" "$conf"; then
    install -m 644 "$snap/site.conf" "$conf"
    nginx -t && systemctl reload nginx
  fi
  test ! -f "$snap/old-target" || curl --fail --silent --unix-socket /run/khaaban/api.sock http://localhost/api/health || true
  sha256sum "$web/index.html"
}
if [ "${2:-}" = rollback ]; then
  test -s "$snap/site.conf"
  test "$(readlink "$web")" = "$new/public"
  undo
  exit
fi
test -s "$new/public/index.html"
test -s "$new/public/catalog.json"
test -f "$new/api/server.py"
test "$(find public/sound -name '*.mp3' | wc -l)" = 48
# Keep both previous story URLs available for old tabs during the service worker update.
for n in {0..9}; do
  test -s "public/sound/tale$n.mp3"
  for alias in t book; do
    ln -s "tale$n.mp3" "public/sound/$alias$n.mp3"
  done
done
command -v ffprobe ffmpeg
nginx -t
test ! -e "$snap"
mkdir -p "$snap"
cp -p "$conf" "$snap/site.conf"
grep -q 'server_name sleep.smarbiz.sbs;' "$conf"
grep -q 'root /var/www/sleep.smarbiz.sbs;' "$conf"
if [ -L "$base/current" ] && [ -L "$web" ]; then
  test "$(readlink "$web")" = "$(readlink "$base/current")/public"
  readlink "$base/current" >"$snap/old-target"
  systemctl start khaaban-backup.service
else
  echo "6adef230ab70cfb7c61f309c22dd72b6a15e943b28820fd5a7b814af38157f73  $conf" | sha256sum -c
  echo "b63ee5d6bd136654e9c9d2e89fd5c6a88973e2ff968bbb9a225be761d0de18a2  $web/index.html" | sha256sum -c
fi
# Only the old locally-created effects referenced by migrated mixes; no old unverified speech.
for f in "$web"/s[0-9]*.mp3; do if [ -f "$f" ];then cp -p "$f" public/; fi; done
if [ -d "$web/.well-known" ];then cp -a "$web/.well-known" public/;fi
if ! id -u khaaban >/dev/null 2>&1;then useradd --system --no-create-home --home-dir "$data" --shell /usr/sbin/nologin khaaban;fi
test "$(getent passwd khaaban|cut -d : -f 6)" = "$data"
install -d -m 700 -o khaaban -g khaaban "$data"
test "$(stat -c %d "$web")" = "$(stat -c %d "$snap")"
chmod 755 "$base" "$base/releases" "$new"
chmod -R a+rX public api vendor
for unit in khaaban.service khaaban-backup.service khaaban-backup.timer;do install -m 644 "ops/$unit" "/etc/systemd/system/$unit";done
systemctl daemon-reload
trap 'rc=$?; echo "sleep release failed, reverting"; undo; exit "$rc"' ERR
ln -sfn "$new" "$base/current"
systemctl enable khaaban.service
systemctl restart khaaban.service
for i in {1..20};do
  if curl -sf --unix-socket /run/khaaban/api.sock http://localhost/api/health; then break; fi
  sleep 1
done
curl -fsS --unix-socket /run/khaaban/api.sock http://localhost/api/health
if ! grep -q 'location /api/' "$conf"; then
  python3 - "$conf" <<'PY'
import sys,pathlib
p=pathlib.Path(sys.argv[1])
s=p.read_text()
assert s.strip().endswith('}') and s.count('listen 443')==1
location="""
  add_header Content-Security-Policy "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; script-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'" always;
  location /api/ {
    access_log off;
    client_max_body_size 68m;
    proxy_read_timeout 140s;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Proto https;
    proxy_pass http://unix:/run/khaaban/api.sock;
  }
}
"""
p.write_text(s.rstrip()[:-1]+location)
PY
  nginx -t
  systemctl reload nginx
fi
curl --retry 6 --retry-all-errors --retry-delay 2 -fsS --resolve sleep.smarbiz.sbs:443:127.0.0.1 https://sleep.smarbiz.sbs/api/health
systemctl enable --now khaaban-backup.timer
systemctl start khaaban-backup.service
ln -s "$new/public" "$snap/previous"
exchange "$web" "$snap/previous"
curl -fsS --resolve sleep.smarbiz.sbs:443:127.0.0.1 https://sleep.smarbiz.sbs/ | cmp - public/index.html
curl -fsS --resolve sleep.smarbiz.sbs:443:127.0.0.1 https://sleep.smarbiz.sbs/sw.js | cmp - public/sw.js
systemctl is-active khaaban.service khaaban-backup.timer
echo "KHAABAN_LIVE=$id"
