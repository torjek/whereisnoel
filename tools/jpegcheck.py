#!/usr/bin/env python3
"""Check that JPEG files carry pixels only: no EXIF, GPS, XMP, IPTC, ICC or comments.

    python3 tools/jpegcheck.py site/photos/*.jpg

Exits non-zero and names the file if anything else is found.
"""
import sys

# Segments a bare JPEG needs. Everything else (APP1 Exif/XMP, APP2 ICC,
# APP13 IPTC, COM comments, ...) is refused.
ALLOWED = {
    0xE0: "APP0",  # JFIF header, checked below
    0xDB: "DQT", 0xC4: "DHT", 0xDD: "DRI", 0xDA: "SOS",
    0xC0: "SOF0", 0xC1: "SOF1", 0xC2: "SOF2",
}


def problems(data: bytes) -> list:
    if data[:2] != b"\xff\xd8":
        return ["not a JPEG"]
    found, i, n = [], 2, len(data)
    while i < n:
        if data[i] != 0xFF:
            return found + ["corrupt segment structure"]
        marker = data[i + 1]
        i += 2
        if marker == 0xD9:  # end of image
            if data[i:].strip(b"\x00"):
                found.append("data after end of image")
            return found
        if marker == 0xFF:
            i -= 1
            continue
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            continue
        length = int.from_bytes(data[i:i + 2], "big")
        body = data[i + 2:i + length]
        if marker not in ALLOWED:
            found.append(f"segment 0x{marker:02X}" + (f" ({body[:4]!r})" if body[:4] else ""))
        elif marker == 0xE0 and (body[:5] != b"JFIF\x00" or body[12:14] != b"\x00\x00"):
            found.append("APP0 that is not a plain JFIF header")
        i += length
        if marker == 0xDA:  # skip entropy-coded scan data
            while i < n - 1 and not (data[i] == 0xFF and data[i + 1] not in (0x00, *range(0xD0, 0xD8))):
                i += 1
    return found + ["missing end of image"]


def main(paths):
    bad = 0
    for path in paths:
        with open(path, "rb") as fh:
            issues = problems(fh.read())
        if issues:
            bad += 1
            print(f"{path}: {', '.join(issues)}")
    if not bad and paths:
        print(f"{len(paths)} photo(s) clean")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
