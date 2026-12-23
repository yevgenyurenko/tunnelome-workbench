#!/usr/bin/env python3
"""Generate crisp application icons (PNG and multi-size Windows ICO) using stdlib only."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path


def _clamp(v: float) -> int:
    return max(0, min(255, int(round(v))))


def _render_icon(size: int) -> bytes:
    """Render an RGBA bitmap depicting a stylized protein tunnel channel."""
    pixels = bytearray(size * size * 4)
    center = (size - 1) / 2.0
    radius_outer = size * 0.45

    for y in range(size):
        ny = (y - center) / radius_outer
        for x in range(size):
            nx = (x - center) / radius_outer
            idx = (y * size + x) * 4

            # Rounded-square background mask
            corner = 0.28
            ax = max(abs(nx) - (1.0 - corner), 0.0)
            ay = max(abs(ny) - (1.0 - corner), 0.0)
            sd = math.hypot(ax, ay) - corner
            if sd > 0.04:
                continue
            alpha = 255 if sd <= -0.02 else _clamp(255 * (0.04 - sd) / 0.06)

            # Deep teal-navy vertical gradient background
            t = max(0.0, min(1.0, (ny + 1.0) * 0.5))
            r = 15 + 14 * t
            g = 42 + 26 * (1.0 - t)
            b = 68 + 42 * (1.0 - t)

            # Soft outer rim highlight
            if -0.06 <= sd <= 0.0:
                r += 24
                g += 58
                b += 68

            # Curved protein tunnel cavity (S-shaped channel from bottom-left to top-right)
            curve_x = 0.26 * math.sin(ny * 2.2) + 0.14 * ny
            dist_curve = abs(nx - curve_x)
            # Pinch bottleneck near center
            width = 0.30 - 0.10 * math.exp(-((ny + 0.05) ** 2) / 0.14)
            end_fade = 1.0 - max(0.0, (abs(ny) - 0.72) / 0.22)
            end_fade = max(0.0, min(1.0, end_fade))

            if end_fade > 0.0:
                if dist_curve < width + 0.10:
                    # Cyan-teal glow halo around tunnel wall
                    halo = max(0.0, 1.0 - dist_curve / (width + 0.10)) * end_fade
                    r = r * (1.0 - 0.55 * halo) + 28 * (0.55 * halo)
                    g = g * (1.0 - 0.65 * halo) + 195 * (0.65 * halo)
                    b = b * (1.0 - 0.65 * halo) + 215 * (0.65 * halo)

                if dist_curve < width:
                    # Inner luminous channel
                    core = (1.0 - (dist_curve / width) ** 2) * end_fade
                    r = r * (1.0 - core) + 225 * core
                    g = g * (1.0 - core) + 250 * core
                    b = b * (1.0 - core) + 255 * core

            # Bottleneck marker ring (amber accent at center pinch)
            by = ny + 0.05
            bx = nx - (0.26 * math.sin(-0.05 * 2.2) + 0.14 * (-0.05))
            bd = math.hypot(bx, by)
            ring = math.exp(-((bd - 0.20) ** 2) / 0.0022)
            if bd < 0.11:
                dot = 1.0 - (bd / 0.11) ** 2
                r = r * (1.0 - 0.85 * dot) + 255 * (0.85 * dot)
                g = g * (1.0 - 0.85 * dot) + 178 * (0.85 * dot)
                b = b * (1.0 - 0.85 * dot) + 56 * (0.85 * dot)
            elif ring > 0.05:
                w = min(1.0, ring * 0.85)
                r = r * (1.0 - w) + 255 * w
                g = g * (1.0 - w) + 168 * w
                b = b * (1.0 - w) + 46 * w

            pixels[idx] = _clamp(r)
            pixels[idx + 1] = _clamp(g)
            pixels[idx + 2] = _clamp(b)
            pixels[idx + 3] = alpha
    return bytes(pixels)


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def encode_png(size: int, rgba: bytes) -> bytes:
    raw = bytearray()
    stride = size * 4
    for y in range(size):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=9)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def encode_ico(sizes: tuple[int, ...] = (16, 32, 48, 64, 256)) -> bytes:
    images = [(s, encode_png(s, _render_icon(s))) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    blobs = bytearray()
    for size, png_data in images:
        w = 0 if size >= 256 else size
        h = 0 if size >= 256 else size
        entries.extend(struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png_data), offset))
        blobs.extend(png_data)
        offset += len(png_data)
    return header + bytes(entries) + bytes(blobs)


def generate_all(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for size in (64, 128, 256):
        (output_dir / f"tunnelome-{size}.png").write_bytes(encode_png(size, _render_icon(size)))
    (output_dir / "tunnelome.ico").write_bytes(encode_ico())


if __name__ == "__main__":
    target = Path(__file__).resolve().parent / "assets"
    generate_all(target)
    print(f"Generated icons in {target}")
