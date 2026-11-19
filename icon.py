#!/usr/bin/env python3
"""
The Job Hunter icon (a white target on blue), drawn with the standard library only.

    python icon.py --icns "Job Hunter.app/Contents/Resources/icon.icns"     Mac app icon (used by setup_app.sh)

The dashboard serves it to your phone for "Add to Home Screen" (png(180, rounded=False)).
"""
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

BLUE, WHITE = (45, 91, 227), (255, 255, 255)
RINGS = [(0.34, WHITE), (0.255, BLUE), (0.17, WHITE), (0.085, BLUE)]  # radius as a share of the side


def _clamp(x):
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def png(size, rounded=True):
    """PNG bytes. rounded=True: macOS-style rounded square with a transparent margin; False: full-bleed square
    (iOS rounds home-screen icons itself)."""
    inset = size * 0.1 if rounded else 0.0
    side = size - 2 * inset
    corner = side * 0.225 if rounded else 0.0
    c = size / 2
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            px, py = x + 0.5, y + 0.5
            # rounded-square coverage
            dx = max(abs(px - c) - (side / 2 - corner), 0.0)
            dy = max(abs(py - c) - (side / 2 - corner), 0.0)
            edge = (dx * dx + dy * dy) ** 0.5 - corner if corner else max(abs(px - c), abs(py - c)) - side / 2
            alpha = _clamp(0.5 - edge)
            r, g, b = BLUE
            d = ((px - c) ** 2 + (py - c) ** 2) ** 0.5
            for rad, col in RINGS:
                k = _clamp(rad * side - d + 0.5)
                if k:
                    r, g, b = (r + (col[0] - r) * k, g + (col[1] - g) * k, b + (col[2] - b) * k)
            row += bytes((int(r), int(g), int(b), int(alpha * 255)))
        rows.append(bytes(row))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def icns(out):
    """Mac app icon via the built-in iconutil."""
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "icon.iconset"
        iconset.mkdir()
        for s in (16, 32, 128, 256, 512):
            (iconset / f"icon_{s}x{s}.png").write_bytes(png(s))
            (iconset / f"icon_{s}x{s}@2x.png").write_bytes(png(s * 2))
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--icns":
        icns(sys.argv[2])
    else:
        print(__doc__)
