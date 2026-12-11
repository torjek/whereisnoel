#!/usr/bin/env python3
"""Publish queued posts whose delay has passed. Run by .github/workflows/publish.yml.

Needs the AGE_SECRET_KEY environment variable. Workflow logs are public, so
this prints counts only: never a caption, a place or a coordinate.
"""
import base64
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import jpegcheck

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "queue"
SITE = ROOT / "site"
FIELDS = ("lat", "lon", "date", "where", "caption", "w", "h")


def output(released: bool):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as fh:
            fh.write(f"released={'true' if released else 'false'}\n")


def decrypt(path: Path, keyfile: str) -> bytes:
    if shutil.which("age"):
        return subprocess.run(["age", "-d", "-i", keyfile, str(path)], capture_output=True, check=True).stdout
    import pyrage
    key = Path(keyfile).read_text().strip()
    return pyrage.decrypt(path.read_bytes(), [pyrage.x25519.Identity.from_str(key)])


def when(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def main() -> int:
    items = sorted(QUEUE.glob("*.age"))
    check = os.environ.get("CHECK_KEY") == "1"  # set on deploys, not on the half-hourly runs
    if not items and not check:
        print("Queue is empty.")
        output(False)
        return 0
    # Accept the key alone or the whole key file (with its comment lines).
    lines = [l.strip() for l in os.environ.get("AGE_SECRET_KEY", "").splitlines()]
    key = next((l for l in lines if l.startswith("AGE-SECRET-KEY-")), "")
    if not key:
        print("::error::The AGE_SECRET_KEY secret is missing, so queued posts cannot be published.")
        output(False)
        return 1
    now = dt.datetime.now(dt.timezone.utc)
    if os.environ.get("RELEASE_NOW"):  # tests only
        now = when(os.environ["RELEASE_NOW"])

    due, waiting = [], []
    with tempfile.TemporaryDirectory() as tmp:
        keyfile = os.path.join(tmp, "key.txt")
        fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(key + "\n")
        if check:
            # tools/keycheck.age holds a fixed word, encrypted to tools/recipient.txt.
            try:
                ok = decrypt(ROOT / "tools" / "keycheck.age", keyfile).strip() == b"whereisnoel"
            except Exception:
                ok = False
            if not ok:
                print("::error::AGE_SECRET_KEY does not match tools/recipient.txt, so queued posts could not be published.")
                output(False)
                return 1
            print("Secret key matches.")
        for item in items:
            try:
                payload = json.loads(decrypt(item, keyfile))
                after = when(payload["publish_after"])
            except Exception:
                print(f"::error::Could not decrypt {item.name}. Is AGE_SECRET_KEY the key that matches tools/recipient.txt?")
                output(False)
                return 1
            (due if after <= now else waiting).append((after, item.name, item, payload))

    if due:
        data_file = SITE / "data.json"
        data = json.loads(data_file.read_text())
        # Oldest day first; photos from the same day in the order they were sent.
        due.sort(key=lambda d: (d[3]["post"].get("date", ""), d[3].get("queued", ""), d[1]))
        for _, _, item, payload in due:
            jpeg = base64.b64decode(payload["jpeg"])
            issues = jpegcheck.problems(jpeg)
            if issues:
                print(f"::error::{item.name} still has photo metadata; not publishing it.")
                return 1
            photo = f"photos/{item.stem}.jpg"
            (SITE / photo).write_bytes(jpeg)
            post = {k: payload["post"][k] for k in FIELDS if k in payload["post"]}
            post["photo"] = photo
            data["posts"].append(post)
            item.unlink()
        data_file.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")

    msg = f"Published {len(due)} post(s); {len(waiting)} waiting."
    if waiting:
        soonest = min(w[0] for w in waiting)
        msg += f" Next one is due in about {max(0, (soonest - now).total_seconds()) / 3600:.1f} h."
    print(msg)
    output(bool(due))
    return 0


if __name__ == "__main__":
    sys.exit(main())
