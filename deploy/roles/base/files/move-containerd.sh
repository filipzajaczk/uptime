#!/bin/bash
# Dane Dockera (obrazy containerd i data-root) na dysku zamontowanym w /srv/data.
set -euo pipefail

if ! findmnt -n /srv/data >/dev/null 2>&1; then
  echo "NO_SCSI1"
  exit 0
fi

mkdir -p /srv/data/docker /srv/data/containerd

python3 - <<'PY'
import json
from pathlib import Path
p = Path("/etc/docker/daemon.json")
raw = p.read_text().strip() if p.exists() else ""
data = json.loads(raw) if raw else {}
data["data-root"] = "/srv/data/docker"
p.write_text(json.dumps(data) + "\n")
PY

python3 - <<'PY'
from pathlib import Path
p = Path("/etc/containerd/config.toml")
text = p.read_text()
needle = 'disabled_plugins = ["cri"]\n'
line = 'root = "/srv/data/containerd"\n'
if 'root = "/srv/data/containerd"' not in text:
    if needle not in text:
        raise SystemExit("unexpected containerd config")
    p.write_text(text.replace(needle, needle + "\n" + line, 1))
PY

if [ ! -d /var/lib/containerd ]; then
  echo "ALREADY"
  exit 0
fi

systemctl stop docker.socket docker.service containerd
tar -C /var/lib/containerd -cf - . | tar -C /srv/data/containerd -xf -
mv /var/lib/containerd /var/lib/containerd.bak-uptime
systemctl start containerd
systemctl start docker.socket docker.service
docker info >/dev/null
rm -rf /var/lib/containerd.bak-uptime
echo "CHANGED"
