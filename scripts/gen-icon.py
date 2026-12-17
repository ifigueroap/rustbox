#!/usr/bin/env python3
"""Regenerate the Rustbox app icon from the SVG sources.

Sources:
  src-tauri/icons/icon.svg        master drawing (1024 px canvas, ~10% margin)
  src-tauri/icons/icon-small.svg  simplified, bolder variant for 32 px and below

Steps:
  1. Render icon.svg to src-tauri/app-icon.png (needs rsvg-convert from librsvg).
  2. Run `npm run tauri icon src-tauri/app-icon.png`, which rewrites every file
     in src-tauri/icons/. Delete the android/ and ios/ folders it also writes;
     Rustbox does not ship mobile builds.
  3. Run `python3 scripts/gen-icon.py --small-sizes` to swap the frames of
     32 px and below (32x32.png, the tray icon, Square30x30Logo.png, the
     16/24/32 px ICO frames, and the 16 and 32 px ICNS entries) for renders of
     icon-small.svg.
"""

import io
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src-tauri"
MASTER = ROOT / "icons" / "icon.svg"
SMALL = ROOT / "icons" / "icon-small.svg"
SMALL_MAX = 32


def render(svg: Path, size: int):
    from PIL import Image

    if shutil.which("rsvg-convert") is None:
        sys.exit("rsvg-convert not found; install librsvg (librsvg2-bin on Debian/Ubuntu)")
    png = subprocess.run(
        ["rsvg-convert", "-w", str(size), "-h", str(size), str(svg)],
        check=True,
        capture_output=True,
    ).stdout
    return Image.open(io.BytesIO(png)).convert("RGBA")


def png_bytes(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def packbits(data: bytes) -> bytes:
    """ICNS RLE: literal runs of n+1 bytes (0x00-0x7f), repeats of n+3 (0x80-0xff)."""
    out = bytearray()
    i, n = 0, len(data)
    while i < n:
        run = 1
        while i + run < n and data[i + run] == data[i] and run < 130:
            run += 1
        if run >= 3:
            out.append(0x80 + run - 3)
            out.append(data[i])
            i += run
            continue
        j, literal = i, bytearray()
        while j < n and len(literal) < 128:
            r = 1
            while j + r < n and data[j + r] == data[j] and r < 3:
                r += 1
            if r >= 3:
                break
            literal.append(data[j])
            j += 1
        out.append(len(literal) - 1)
        out += literal
        i = j
    return bytes(out)


def rgb_rle(img) -> bytes:
    """Legacy is32/il32 payload: three PackBits-compressed colour planes."""
    raw = img.convert("RGBA").tobytes()
    return b"".join(packbits(bytes(raw[c::4])) for c in range(3))


def patch_ico(path: Path) -> None:
    data = path.read_bytes()
    count = struct.unpack("<H", data[4:6])[0]
    entries = []
    for i in range(count):
        entry = bytearray(data[6 + 16 * i : 22 + 16 * i])
        width = entry[0] or 256
        size, offset = struct.unpack("<II", entry[8:16])
        blob = data[offset : offset + size]
        if width <= SMALL_MAX:
            blob = png_bytes(render(SMALL, width))
        entries.append((entry, blob))
    out = bytearray(struct.pack("<HHH", 0, 1, count))
    offset = 6 + 16 * count
    blobs = b""
    for entry, blob in entries:
        entry[8:16] = struct.pack("<II", len(blob), offset + len(blobs))
        out += entry
        blobs += blob
    path.write_bytes(bytes(out) + blobs)


def patch_icns(path: Path) -> None:
    data = path.read_bytes()
    chunks = []
    offset = 8
    while offset < len(data):
        kind = data[offset : offset + 4]
        length = struct.unpack(">I", data[offset + 4 : offset + 8])[0]
        chunks.append([kind, data[offset + 8 : offset + length]])
        offset += length
    small16, small32 = render(SMALL, 16), render(SMALL, 32)
    for chunk in chunks:
        kind = chunk[0]
        if kind == b"is32":  # 16x16 RGB
            chunk[1] = rgb_rle(small16)
        elif kind == b"s8mk":  # 16x16 alpha
            chunk[1] = small16.getchannel("A").tobytes()
        elif kind == b"il32":  # 32x32 RGB
            chunk[1] = rgb_rle(small32)
        elif kind == b"l8mk":  # 32x32 alpha
            chunk[1] = small32.getchannel("A").tobytes()
        elif kind in (b"icp4",):  # 16x16 PNG
            chunk[1] = png_bytes(small16)
        elif kind in (b"ic11", b"icp5"):  # 16x16@2x and 32x32 PNG
            chunk[1] = png_bytes(small32)
    body = b"".join(k + struct.pack(">I", len(b) + 8) + b for k, b in chunks)
    path.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)


def main() -> None:
    if "--small-sizes" in sys.argv[1:]:
        icons = ROOT / "icons"
        render(SMALL, 32).save(icons / "32x32.png", optimize=True)
        render(SMALL, 30).save(icons / "Square30x30Logo.png", optimize=True)
        patch_ico(icons / "icon.ico")
        patch_icns(icons / "icon.icns")
        print("small-size frames updated from", SMALL)
        return
    dest = ROOT / "app-icon.png"
    render(MASTER, 1024).save(dest, optimize=True)
    print(dest)


if __name__ == "__main__":
    main()
