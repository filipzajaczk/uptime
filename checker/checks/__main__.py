"""Ręczne uruchomienie kontroli okresowej, np. przy sprawdzaniu celu przed dodaniem.

    python -m checker.checks ssl https://example.com
    python -m checker.checks headers https://example.com
    python -m checker.checks content https://example.com
    python -m checker.checks dns example.com
    python -m checker.checks whois example.com

Dodatkowe zaufane CA, jak w workerze, ze zmiennej WORKER_CA_FILE (np. CA symulatora):

    WORKER_CA_FILE=ca.pem python -m checker.checks ssl https://192.168.1.32:8444
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from urllib.parse import urlsplit

from checker.checks import CHECKS, run_periodic_check


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    kinds = ", ".join(kind.value for kind in CHECKS)
    if len(args) != 2 or args[0] not in {kind.value for kind in CHECKS}:
        print(f"Użycie: python -m checker.checks RODZAJ URL (rodzaje: {kinds})", file=sys.stderr)
        return 2
    kind, url = args
    if "://" not in url:
        url = f"https://{url}"
    job = {"kind": kind, "url": url, "host": urlsplit(url).hostname or url}
    snapshot = run_periodic_check(job, ca_file=os.environ.get("WORKER_CA_FILE") or None)
    payload = snapshot.to_payload("-", datetime.now(UTC))
    del payload["target_id"]
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if snapshot.ok else 1


if __name__ == "__main__":
    sys.exit(main())
