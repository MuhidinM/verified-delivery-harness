#!/bin/bash
# Builds the image and tries it: try_image.sh   (needs Docker; .github/workflows/image.yml runs it on GitHub)
set -eu
IMG=verified-delivery-harness:try
docker build --platform linux/amd64 -q -t $IMG .
docker image inspect $IMG --format '{{.Os}}/{{.Architecture}} {{.Size}} bytes, user {{.Config.User}}'

echo "== all tests, inside the image"
docker run --rm $IMG python -m pytest -q -W ignore 2>&1 | tail -8

echo "== the Halden shift, end to end, inside the image"
docker run --rm $IMG python -m tests.e2e_drive 2>&1 | tail -3

echo "== a box as small as Render's free plan: a tenth of a processor, 512 MB"
docker run --rm --cpus 0.1 --memory 512m $IMG python scripts/small_box.py

echo "== a sandbox: no internet, a working folder that belongs to root, only SIMHOURS_ settings"
docker network create --internal box >/dev/null
mkdir -p /tmp/work /tmp/git && chmod 755 /tmp/work && git init -q --bare /tmp/git/shop.git && chmod -R 777 /tmp/git
for w in /tmp/work /tmp/git; do
  docker run -d --name door --network box -e PORT=9000 -e SIMHOURS_SIGNING_SECRET=not-a-secret -e SIMHOURS_WORKDIR=$w \
    -e SIMHOURS_GIT_REMOTE=/tmp/git -v $w:$w -v /tmp/git:/tmp/git $IMG >/dev/null
  docker run --rm --network box $IMG python -c "
import httpx, time
for _ in range(60):
    try:
        r = httpx.get('http://door:9000/health'); break
    except httpx.HTTPError: time.sleep(1)
print(r.status_code, str(r.json())[:300]); assert r.status_code == 200"
  docker logs door 2>&1 | head -3
  docker exec door python -c "
import asyncio, pathlib, subprocess
from harness.factory.home import Home
h = Home(pathlib.Path('/tmp/p-$(basename $w)/shop'), '/tmp/git/shop.git'); h.write('app.py', '$w')
sha = asyncio.run(h.save(1, 'release 1.0.0', 'o1', '$(basename $w)-run', tag='v1.0.0'))
print('release commit in the remote:', subprocess.run(['git', '-C', '/tmp/git/shop.git', 'cat-file', '-t', sha], capture_output=True, text=True).stdout.strip(), h.push_error)
assert h.push_error is None"
  docker rm -f door >/dev/null
done
