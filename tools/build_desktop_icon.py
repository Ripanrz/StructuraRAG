#!/usr/bin/env python3
"""Generate a deterministic Windows ICO for the Tauri application (stdlib only)."""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "src-tauri" / "icons" / "icon.ico"
SIZE = 256

NAVY = (16, 27, 45, 255)
WHITE = (248, 250, 252, 255)
BLUE = (43, 104, 178, 255)
PALE_BLUE = (194, 218, 245, 255)


def _inside(x: int, y: int, x0: int, y0: int, x1: int, y1: int) -> bool:
    return x0 <= x < x1 and y0 <= y < y1


def build_icon(destination: Path = DESTINATION) -> bytes:
    """Write a valid 256x256, 32-bit BMP-backed ICO without external packages."""
    pixels = bytearray(NAVY * (SIZE * SIZE))

    def paint_rect(x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int, int]) -> None:
        row_pixel = bytes(color)
        for y in range(max(0, y0), min(SIZE, y1)):
            start = (y * SIZE + max(0, x0)) * 4
            count = max(0, min(SIZE, x1) - max(0, x0))
            pixels[start:start + count * 4] = row_pixel * count

    def paint_triangle_fold() -> None:
        for y in range(36, 71):
            first_x = 164 + (y - 36)
            paint_rect(first_x, y, 199, y + 1, PALE_BLUE)

    # Dark square canvas, white document sheet, folded corner, and blue text bars.
    paint_rect(56, 34, 200, 222, WHITE)
    paint_triangle_fold()
    paint_rect(82, 84, 159, 94, BLUE)
    paint_rect(82, 114, 174, 122, BLUE)
    paint_rect(82, 143, 174, 151, BLUE)
    paint_rect(82, 172, 174, 180, BLUE)
    paint_rect(82, 201, 145, 209, BLUE)

    # Add a small blue document spine to make the glyph readable at small sizes.
    paint_rect(56, 34, 67, 222, BLUE)

    # DIB stores rows bottom-up and pixels as BGRA.
    xor_bitmap = bytearray()
    for y in range(SIZE - 1, -1, -1):
        for x in range(SIZE):
            offset = (y * SIZE + x) * 4
            red, green, blue, alpha = pixels[offset:offset + 4]
            xor_bitmap.extend((blue, green, red, alpha))

    # 1-bit AND mask: all pixels are opaque, so every mask bit is zero.
    and_mask = bytes(((SIZE + 31) // 32) * 4 * SIZE)
    image_size = 40 + len(xor_bitmap) + len(and_mask)

    bitmap_header = struct.pack(
        "<IIIHHIIIIII",
        40,           # BITMAPINFOHEADER size
        SIZE,
        SIZE * 2,     # ICO DIB height includes XOR + AND masks
        1,            # planes
        32,           # bits per pixel
        0,            # BI_RGB
        len(xor_bitmap) + len(and_mask),
        0, 0, 0, 0,
    )
    image = bitmap_header + xor_bitmap + and_mask

    icon_header = struct.pack("<HHH", 0, 1, 1)
    icon_entry = struct.pack(
        "<BBBBHHII",
        0 if SIZE == 256 else SIZE,
        0 if SIZE == 256 else SIZE,
        0, 0,
        1,
        32,
        image_size,
        22,           # first image starts immediately after ICONDIR + ICONDIRENTRY
    )
    payload = icon_header + icon_entry + image

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return payload


def main() -> int:
    payload = build_icon()
    print(f"Generated {DESTINATION}")
    print(f"Size: {len(payload):,} bytes")
    print(f"SHA-256: {hashlib.sha256(payload).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
