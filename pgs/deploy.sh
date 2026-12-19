#!/bin/bash
set -euo pipefail
cd /opt/pgs-digital
exec 8>.lock
flock -w 30 8
test -s release.tar.gz
test -s /etc/letsencrypt/live/pgs.smarbiz.sbs/fullchain.pem
test "$(df --output=avail -k /opt|tail -1)" -gt 3000000
nginx -t
before=$(mktemp)
trap 'rm -f "$before"' EXIT
docker ps --format '{{.Names}}' |grep -v '^pgs-digital$'|sort >"$before" || :
dir=app-$(date +%s)
mkdir "$dir"
tar xzf release.tar.gz -C "$dir"
test -s "$dir/public/main.css"
docker image inspect node:24-alpine >/dev/null 2>&1 || docker pull node:24-alpine
docker network inspect pgs-private >/dev/null 2>&1 || docker network create pgs-private
mkdir -p data
chown 1000:1000 data
chmod 700 data
if cmp -s live/server.mjs "$dir/server.mjs" && curl -fsS http://127.0.0.1:18735/api |grep -q revision;then
 echo "Backend unchanged"
else
if docker inspect pgs-digital >/dev/null 2>&1;then
 test "$(docker inspect -f '{{index .Config.Labels "pgs.demo"}}' pgs-digital)" = yes
 docker rm -f pgs-digital
fi
docker run -d --name pgs-digital --label pgs.demo=yes --restart unless-stopped --network pgs-private -p 127.0.0.1:18735:8080 --memory 160m --cpus .45 --user 1000:1000 --pids-limit 48 --read-only --cap-drop ALL --security-opt no-new-privileges -v "$PWD/data:/data" -v "$PWD/$dir/server.mjs:/server.mjs:ro" -e DB=/data/demo.sqlite node:24-alpine node /server.mjs
sleep 2
fi
curl -fsS http://127.0.0.1:18735/api |grep -q revision
ln -s "$dir" next-$$
mv -Tf next-$$ live
conf=/etc/nginx/sites-enabled/pgs-digital-https
if ! cmp -s live/nginx.conf "$conf";then
 test ! -f "$conf" || cp "$conf" previous.conf
 cp live/nginx.conf "$conf"
 if ! nginx -t;then if test -f previous.conf;then cp previous.conf "$conf";else rm "$conf";fi;exit 1;fi
 systemctl reload nginx
fi
sleep 1
curl -fsS --resolve pgs.smarbiz.sbs:443:127.0.0.1 https://pgs.smarbiz.sbs/ |grep -q 'PGS Digital'
curl -fsS --resolve pgs.smarbiz.sbs:443:127.0.0.1 https://pgs.smarbiz.sbs/api |grep -q revision
curl -fsS --resolve beonmeet.smarbiz.sbs:443:127.0.0.1 https://beonmeet.smarbiz.sbs/ -o /dev/null
echo PGS_OK
docker stats --no-stream --format '{{.MemUsage}} {{.CPUPerc}}' pgs-digital
du -sh "$dir" data
echo "Missing containers: $(comm -23 "$before" <(docker ps --format '{{.Names}}' |sort)|wc -l)"
