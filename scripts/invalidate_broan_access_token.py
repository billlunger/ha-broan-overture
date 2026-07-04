#!/usr/bin/env python3
"""Invalidate only the Broan Overture access token in Home Assistant storage.

This is a local test helper for the integration's refresh-on-401 path. It leaves
the refresh token untouched, so the next Home Assistant poll should recover by
refreshing the token and retrying the request.

Stop Home Assistant before running this script. Editing `.storage` while Home
Assistant is running can lose changes.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

DOMAIN = "broan_overture"
TOKEN_PREFIX = "invalid-access-token-for-refresh-test"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Corrupt Broan Overture access_token for a refresh test.",
    )
    parser.add_argument(
        "ha_config",
        type=Path,
        help="Home Assistant config directory containing .storage/core.config_entries.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm Home Assistant is stopped and write the modified file.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    storage_path = args.ha_config / ".storage" / "core.config_entries"
    if not storage_path.exists():
        print(f"Not found: {storage_path}", file=sys.stderr)
        return 2

    if not args.yes:
        print("Dry run only. Stop Home Assistant, then rerun with --yes.")

    raw = storage_path.read_text(encoding="utf-8")
    payload = json.loads(raw)
    entries = payload.get("data", {}).get("entries", [])
    if not isinstance(entries, list):
        print("Unexpected core.config_entries shape: data.entries is not a list")
        return 2

    changed_entries: list[str] = []
    invalid_token = f"{TOKEN_PREFIX}-{int(time.time())}"
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("domain") != DOMAIN:
            continue
        data = entry.get("data")
        if not isinstance(data, dict) or "access_token" not in data:
            continue
        data["access_token"] = invalid_token
        changed_entries.append(entry.get("title") or entry.get("entry_id") or DOMAIN)

    if not changed_entries:
        print(f"No {DOMAIN} config entries with an access_token were found.")
        return 1

    print("Entries to modify:")
    for title in changed_entries:
        print(f"  - {title}")

    if not args.yes:
        return 0

    backup_path = storage_path.with_name(
        f"{storage_path.name}.bak.{time.strftime('%Y%m%d-%H%M%S')}"
    )
    shutil.copy2(storage_path, backup_path)
    storage_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Backed up original to: {backup_path}")
    print(f"Wrote invalid access token to: {storage_path}")
    print("Start Home Assistant and watch the integration recover without reauth.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
