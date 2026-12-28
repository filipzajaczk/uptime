#!/bin/bash
# Jednorazowo kopiuje dane ze starego wolumenu Dockera na bind /srv/data/uptime/pgdata.
set -euo pipefail
new=/srv/data/uptime/pgdata
old=/srv/data/docker/volumes/uptime_postgres_data/_data
mkdir -p "$new"
if [ ! -f "$new/PG_VERSION" ] && [ -f "$old/PG_VERSION" ]; then
  docker stop uptime-backend uptime-db || true
  cp -a "$old"/. "$new"/
  chown 70:70 "$new"
  echo "CHANGED"
else
  echo "ALREADY"
fi
