#!/usr/bin/env python3
"""Queue a photo for the map.

    python3 tools/post.py PHOTO --caption "Short text" [options]

Reads the location from the photo, rounds it, strips every bit of metadata,
and writes queue/<id>.age: the post encrypted to tools/recipient.txt. Only the
publish workflow can decrypt it, and it waits until the delay has passed.
The original photo is never written into the repository.

Options:
  --caption TEXT      text shown under the photo
  --at LAT,LON        location to use when the photo has none (or to override it)
  --place NAME        name the place, e.g. "Hoi An, Vietnam" (default: the country)
  --date YYYY-MM-DD   date to show (default: the day the photo was taken)
  --delay-hours H     hours before the post may go live (default 6)
  --precision N       decimal places kept in coordinates (default 1, about 11 km)
  --preview FILE      also save the cleaned JPEG here, to look at before posting
  --dry-run           show what would be queued, write nothing
"""
import argparse
import base64
import datetime as dt
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

import jpegcheck

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
QUEUE = ROOT / "queue"
MAX_SIDE = 1600
QUALITY = 82

try:  # iPhone photos
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pillow_heif = None

# Natural Earth short names -> how they read in "Last seen in ...".
NAMES = {
    "Philippines": "the Philippines", "Maldives": "the Maldives", "Netherlands": "the Netherlands",
    "United States of America": "the United States", "United Kingdom": "the United Kingdom",
    "United Arab Emirates": "the United Arab Emirates", "Bahamas": "the Bahamas", "Gambia": "the Gambia",
    "Dem. Rep. Congo": "the Democratic Republic of the Congo", "Central African Rep.": "the Central African Republic",
    "Dominican Rep.": "the Dominican Republic", "Czechia": "Czechia", "Bosnia and Herz.": "Bosnia and Herzegovina",
    "Eq. Guinea": "Equatorial Guinea", "S. Sudan": "South Sudan", "W. Sahara": "Western Sahara",
    "Solomon Is.": "the Solomon Islands", "Marshall Is.": "the Marshall Islands", "Cook Is.": "the Cook Islands",
    "N. Mariana Is.": "the Northern Mariana Islands", "Fr. Polynesia": "French Polynesia",
    "Br. Indian Ocean Ter.": "the British Indian Ocean Territory", "Faeroe Is.": "the Faroe Islands",
    "Falkland Is.": "the Falkland Islands", "Cayman Is.": "the Cayman Islands",
    "St. Kitts and Nevis": "Saint Kitts and Nevis", "St. Vin. and Gren.": "Saint Vincent and the Grenadines",
    "Antigua and Barb.": "Antigua and Barbuda", "Macao": "Macau",
}


def fail(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def exif_location(exif):
    gps = exif.get_ifd(0x8825)
    if not gps or 2 not in gps or 4 not in gps:
        return None

    def degrees(value, ref, negative):
        d, m, s = (float(x) for x in value)
        v = d + m / 60 + s / 3600
        ref = ref.decode() if isinstance(ref, bytes) else (ref or "")
        return -v if ref.strip().upper() == negative else v

    lat = degrees(gps[2], gps.get(1), "S")
    lon = degrees(gps[4], gps.get(3), "W")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return lat, lon


def exif_date(exif):
    for value in (exif.get_ifd(0x8769).get(0x9003), exif.get(0x0132)):
        if isinstance(value, bytes):
            value = value.decode(errors="ignore")
        if isinstance(value, str) and len(value) >= 10:
            try:
                return dt.date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
            except ValueError:
                pass
    return None


def inside(lon, lat, ring):
    hit, j = False, len(ring) - 1
    for i in range(len(ring)):
        (xi, yi), (xj, yj) = ring[i], ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def country(lat, lon):
    """Country the point is in, or the nearest one within about 50 km."""
    import math
    data = json.loads((TOOLS / "countries.json").read_text())
    for c in data:
        for poly in c["polygons"]:
            if inside(lon, lat, poly[0]) and not any(inside(lon, lat, hole) for hole in poly[1:]):
                return c["name"]
    best, best_km = None, 50.0
    k = math.cos(math.radians(lat))
    for c in data:
        for poly in c["polygons"]:
            ring = poly[0]
            for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
                ax, ay, bx, by = (x1 - lon) * k, y1 - lat, (x2 - lon) * k, y2 - lat
                dx, dy = bx - ax, by - ay
                t = 0 if dx == dy == 0 else max(0, min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
                km = math.hypot(ax + t * dx, ay + t * dy) * 111.2
                if km < best_km:
                    best, best_km = c["name"], km
    return best


def clean_jpeg(img):
    """Re-encode from pixels alone, in sRGB, at most MAX_SIDE px."""
    img = ImageOps.exif_transpose(img)
    icc = img.info.get("icc_profile")
    if icc:
        try:
            img = ImageCms.profileToProfile(
                img, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"), outputMode="RGB"
            )
        except Exception:
            pass
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    bare = Image.frombytes("RGB", img.size, img.tobytes())
    out = io.BytesIO()
    bare.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    data = out.getvalue()
    issues = jpegcheck.problems(data)
    if issues:
        fail(f"cleaned photo still has metadata: {issues}")
    return data, bare.size


def encrypt(payload: bytes, out: Path):
    recipients = TOOLS / "recipient.txt"
    if shutil.which("age"):
        subprocess.run(["age", "-R", str(recipients), "-o", str(out)], input=payload, check=True)
        return
    try:
        import pyrage
    except ImportError:
        fail("needs the age tool: apt-get install -y age (or pip install pyrage)")
    keys = [pyrage.x25519.Recipient.from_str(line.strip())
            for line in recipients.read_text().splitlines() if line.strip() and not line.startswith("#")]
    out.write_bytes(pyrage.encrypt(payload, keys))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photo")
    ap.add_argument("--caption", default="")
    ap.add_argument("--at")
    ap.add_argument("--place")
    ap.add_argument("--date")
    ap.add_argument("--delay-hours", type=float, default=6)
    ap.add_argument("--precision", type=int, default=1)
    ap.add_argument("--preview")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.delay_hours < 6:
        fail("the delay is at least 6 hours")
    src = Path(a.photo).resolve()
    if not src.is_file():
        fail(f"no such file: {a.photo}")
    if ROOT in src.parents:
        print("warning: the original photo is inside the repository; keep it out of git", file=sys.stderr)
    try:
        img = Image.open(src)
        img.load()
    except Exception as e:
        hint = " (HEIC needs: pip install pillow-heif)" if src.suffix.lower() in (".heic", ".heif") and not pillow_heif else ""
        fail(f"cannot read the photo: {e}{hint}")
    exif = img.getexif()

    if a.at:
        try:
            lat, lon = (float(v) for v in a.at.replace(" ", "").split(","))
        except ValueError:
            fail("--at needs LAT,LON, e.g. --at 15.88,108.33")
        source = "given"
    else:
        found = exif_location(exif)
        if not found:
            fail("the photo has no location. Ask where it was taken and pass --at LAT,LON")
        lat, lon = found
        source = "photo"

    if a.place:
        where = "in " + a.place.strip()
    else:
        name = country(lat, lon)
        where = f"in {NAMES.get(name, name)}" if name else "at sea"

    if a.date:
        date = dt.date.fromisoformat(a.date)
    else:
        date = exif_date(exif) or dt.datetime.now(dt.timezone.utc).date()

    jpeg, (w, h) = clean_jpeg(img)
    now = dt.datetime.now(dt.timezone.utc)
    publish_after = (now + dt.timedelta(hours=a.delay_hours)).replace(microsecond=0)
    post = {
        "lat": round(lat, a.precision),
        "lon": round(lon, a.precision),
        "date": date.isoformat(),
        "where": where,
        "caption": a.caption.strip(),
        "w": w,
        "h": h,
    }
    payload = json.dumps({
        "v": 1,
        "publish_after": publish_after.isoformat().replace("+00:00", "Z"),
        "queued": now.isoformat().replace("+00:00", "Z"),  # keeps the order photos were sent in
        "post": post,
        "jpeg": base64.b64encode(jpeg).decode(),
    }).encode()

    if len(post["caption"]) > 300:
        print("warning: long caption; the site is made for a sentence or two", file=sys.stderr)
    if a.preview:
        Path(a.preview).write_bytes(jpeg)
    print(f"Location ({source}): {post['lat']}, {post['lon']}, shown as \"{where}\"")
    print(f"Date: {post['date']}   Photo: {w}x{h}, {len(jpeg) // 1024} KB, no metadata")
    print(f"Caption: {post['caption'] or '(none)'}")
    print(f"Goes live after: {publish_after:%Y-%m-%d %H:%M} UTC ({a.delay_hours:g} h from now)")
    if a.dry_run:
        print("Dry run: nothing written.")
        return
    QUEUE.mkdir(exist_ok=True)
    out = QUEUE / f"{secrets.token_hex(6)}.age"
    encrypt(payload, out)
    print(f"Queued: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
