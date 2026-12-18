"""Minimal pure-Python PNG reader/writer used for sprite validation.

Supports the PNG variants pokeemerald uses (indexed, 1/2/4/8 bit) plus
8-bit RGB/RGBA input.  Non-indexed images with at most ``max_colors`` distinct
colours are converted to indexed PNGs (which is what gbagfx needs for
``.4bpp``/``.1bpp`` output).
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

PNG_SIG = b"\x89PNG\r\n\x1a\n"


class PngError(ValueError):
    pass


@dataclass
class PngInfo:
    width: int = 0
    height: int = 0
    bit_depth: int = 8
    color_type: int = 3
    interlace: int = 0
    palette: list[tuple[int, int, int]] = field(default_factory=list)
    trns: list[int] = field(default_factory=list)
    idat: bytes = b""

    @property
    def is_indexed(self) -> bool:
        return self.color_type == 3

    @property
    def num_colors(self) -> int:
        if self.is_indexed:
            return len(self.palette)
        return -1


def parse_png(data: bytes) -> PngInfo:
    if not data.startswith(PNG_SIG):
        raise PngError("not a PNG file")
    info = PngInfo()
    idat = bytearray()
    i = 8
    seen_ihdr = False
    while i + 8 <= len(data):
        length = struct.unpack(">I", data[i:i + 4])[0]
        typ = data[i + 4:i + 8]
        chunk = data[i + 8:i + 8 + length]
        i += 12 + length
        if typ == b"IHDR":
            (w, h, bd, ct, _comp, _filt, inter) = struct.unpack(">IIBBBBB", chunk)
            info.width, info.height = w, h
            info.bit_depth, info.color_type, info.interlace = bd, ct, inter
            seen_ihdr = True
        elif typ == b"PLTE":
            info.palette = [tuple(chunk[j:j + 3]) for j in range(0, len(chunk), 3)]
        elif typ == b"tRNS":
            info.trns = list(chunk)
        elif typ == b"IDAT":
            idat += chunk
        elif typ == b"IEND":
            break
    if not seen_ihdr:
        raise PngError("PNG has no IHDR")
    info.idat = bytes(idat)
    return info


def _channels(color_type: int) -> int:
    return {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]


def _unfilter(raw: bytes, width: int, height: int, bpp: int, row_bytes: int) -> bytes:
    out = bytearray()
    prev = bytearray(row_bytes)
    i = 0
    for _y in range(height):
        if i >= len(raw):
            raise PngError("truncated image data")
        ft = raw[i]
        i += 1
        row = bytearray(raw[i:i + row_bytes])
        if len(row) != row_bytes:
            raise PngError("truncated scanline")
        i += row_bytes
        for x in range(row_bytes):
            a = row[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if ft == 1:
                row[x] = (row[x] + a) & 0xFF
            elif ft == 2:
                row[x] = (row[x] + b) & 0xFF
            elif ft == 3:
                row[x] = (row[x] + ((a + b) >> 1)) & 0xFF
            elif ft == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[x] = (row[x] + pr) & 0xFF
            elif ft != 0:
                raise PngError(f"unsupported filter type {ft}")
        out += row
        prev = row
    return bytes(out)


def _samples(row: bytes, width: int, bit_depth: int) -> list[int]:
    if bit_depth == 8:
        return list(row[:width])
    per_byte = 8 // bit_depth
    mask = (1 << bit_depth) - 1
    vals = []
    for b in row:
        for k in range(per_byte):
            vals.append((b >> (8 - bit_depth * (k + 1))) & mask)
            if len(vals) == width:
                return vals
    return vals


def read_rgba(data: bytes) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """Decode a PNG into (width, height, flat RGBA pixels)."""
    info = parse_png(data)
    if info.interlace:
        raise PngError("interlaced PNGs are not supported")
    if info.color_type not in (0, 2, 3, 4, 6):
        raise PngError(f"unsupported color type {info.color_type}")
    ch = _channels(info.color_type)
    bits_pp = ch * info.bit_depth
    bpp = max(1, bits_pp // 8)
    row_bytes = (info.width * bits_pp + 7) // 8
    raw = zlib.decompress(info.idat)
    pixels_raw = _unfilter(raw, info.width, info.height, bpp, row_bytes)
    out: list[tuple[int, int, int, int]] = []
    for y in range(info.height):
        row = pixels_raw[y * row_bytes:(y + 1) * row_bytes]
        if info.color_type == 3:
            idxs = _samples(row, info.width, info.bit_depth)
            for idx in idxs:
                if idx >= len(info.palette):
                    raise PngError("palette index out of range")
                r, g, b = info.palette[idx]
                a = info.trns[idx] if idx < len(info.trns) else 255
                out.append((r, g, b, a))
        elif info.color_type == 0:
            vals = _samples(row, info.width, info.bit_depth)
            scale = 255 // ((1 << info.bit_depth) - 1) if info.bit_depth < 8 else 1
            out.extend((v * scale, v * scale, v * scale, 255) for v in vals)
        elif info.color_type == 4:
            vals = _samples(row, info.width * 2, info.bit_depth)
            out.extend((vals[i], vals[i], vals[i], vals[i + 1])
                       for i in range(0, len(vals), 2))
        elif info.color_type == 2:
            vals = _samples(row, info.width * 3, info.bit_depth)
            out.extend((vals[i], vals[i + 1], vals[i + 2], 255)
                       for i in range(0, len(vals), 3))
        else:  # 6
            vals = _samples(row, info.width * 4, info.bit_depth)
            out.extend((vals[i], vals[i + 1], vals[i + 2], vals[i + 3])
                       for i in range(0, len(vals), 4))
    return info.width, info.height, out


def _chunk(typ: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + typ + payload
            + struct.pack(">I", zlib.crc32(typ + payload) & 0xFFFFFFFF))


def write_indexed_png(width: int, height: int, indices: list[int],
                      palette: list[tuple[int, int, int]],
                      alphas: list[int] | None = None) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    plte = b"".join(bytes(c) for c in palette)
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += bytes(indices[y * width:(y + 1) * width])
    chunks = [ _chunk(b"IHDR", ihdr), _chunk(b"PLTE", plte) ]
    if alphas and any(a != 255 for a in alphas):
        chunks.append(_chunk(b"tRNS", bytes(alphas[:len(palette)])))
    chunks.append(_chunk(b"IDAT", zlib.compress(bytes(raw), 9)))
    chunks.append(_chunk(b"IEND", b""))
    return PNG_SIG + b"".join(chunks)


def ensure_indexed(data: bytes, max_colors: int = 16) -> tuple[bytes, list[str]]:
    """Return PNG bytes usable by gbagfx plus a list of conversion notes."""
    info = parse_png(data)
    notes: list[str] = []
    if info.is_indexed and len(info.palette) <= max_colors:
        return data, notes
    w, h, pixels = read_rgba(data)
    has_alpha = any(a < 128 for (_r, _g, _b, a) in pixels)
    palette: list[tuple[int, int, int]] = []
    alphas: list[int] = []
    if has_alpha:
        palette.append((0, 0, 0))
        alphas.append(0)
    lookup: dict[tuple[int, int, int, int], int] = {}
    indices: list[int] = []
    for px in pixels:
        if px[3] < 128:
            if not has_alpha:
                raise PngError("image mixes transparent and opaque pixels but has no alpha channel")
            indices.append(0)
            continue
        key = px
        if key not in lookup:
            if len(palette) >= max_colors:
                raise PngError(
                    f"image has more than {max_colors} colours; "
                    "reduce it to a GBA palette first")
            lookup[key] = len(palette)
            palette.append((px[0], px[1], px[2]))
            alphas.append(255)
        indices.append(lookup[key])
    if not palette:
        palette.append((0, 0, 0))
        alphas.append(0)
    notes.append(f"converted to indexed PNG ({len(palette)} colours)")
    return write_indexed_png(w, h, indices, palette, alphas), notes
