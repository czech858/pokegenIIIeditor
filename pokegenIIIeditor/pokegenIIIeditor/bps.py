"""Minimal BPS patch encoder/decoder (https://byuu.org/programming/bps)."""

from __future__ import annotations

import struct
import zlib

MAGIC = b"BPS1"

SOURCE_READ = 0
TARGET_READ = 1
SOURCE_COPY = 2
TARGET_COPY = 3


class BpsError(ValueError):
    pass


def _varint(value: int) -> bytes:
    if value < 0:
        raise BpsError("negative varint")
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value == 0:
            out.append(b)
            return bytes(out)
        out.append(b | 0x80)


def _read_varint(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise BpsError("truncated varint")
        b = data[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        if not b & 0x80:
            return value, pos
        shift += 7


def _action(action: int, length: int) -> bytes:
    return _varint(((length - 1) << 2) | action)


def encode(source: bytes, target: bytes, metadata: bytes = b"") -> bytes:
    """Create a BPS patch turning ``source`` into ``target``."""
    actions = bytearray()
    i = 0
    n = len(target)
    ns = len(source)
    while i < n:
        if i < ns and source[i] == target[i]:
            j = i
            while j < n and j < ns and source[j] == target[j]:
                j += 1
            actions += _action(SOURCE_READ, j - i)
            i = j
        else:
            j = i
            while j < n and not (j < ns and source[j] == target[j]):
                j += 1
            chunk = target[i:j]
            actions += _action(TARGET_READ, len(chunk))
            actions += chunk
            i = j
    header = (MAGIC + _varint(len(source)) + _varint(len(target))
              + _varint(len(metadata)) + metadata + bytes(actions))
    footer = (struct.pack("<I", zlib.crc32(source) & 0xFFFFFFFF)
              + struct.pack("<I", zlib.crc32(target) & 0xFFFFFFFF))
    patch = header + footer
    return patch + struct.pack("<I", zlib.crc32(patch) & 0xFFFFFFFF)


def _decode_signed(value: int) -> int:
    return -(value >> 1) - 1 if value & 1 else value >> 1


def apply(source: bytes, patch: bytes) -> bytes:
    """Apply a BPS patch to ``source`` (full decoder used by tests)."""
    if not patch.startswith(MAGIC):
        raise BpsError("not a BPS patch")
    body = patch[:-4]
    if zlib.crc32(body) & 0xFFFFFFFF != struct.unpack("<I", patch[-4:])[0]:
        raise BpsError("bad patch CRC")
    source_size, pos = _read_varint(body, 4)
    target_size, pos = _read_varint(body, pos)
    meta_size, pos = _read_varint(body, pos)
    pos += meta_size
    source_crc, target_crc = struct.unpack("<II", body[-8:])
    if len(source) != source_size or zlib.crc32(source) & 0xFFFFFFFF != source_crc:
        raise BpsError("source ROM does not match the patch")
    actions = body[pos:-8]
    out = bytearray()
    src_rel = 0
    tgt_rel = 0
    i = 0
    while i < len(actions):
        data, i = _read_varint(actions, i)
        length = (data >> 2) + 1
        action = data & 3
        if action == SOURCE_READ:
            out += source[len(out):len(out) + length]
        elif action == TARGET_READ:
            out += actions[i:i + length]
            i += length
        elif action == SOURCE_COPY:
            delta, i = _read_varint(actions, i)
            src_rel += _decode_signed(delta)
            out += source[src_rel:src_rel + length]
            src_rel += length
        else:
            delta, i = _read_varint(actions, i)
            tgt_rel += _decode_signed(delta)
            out += out[tgt_rel:tgt_rel + length]
            tgt_rel += length
    if len(out) != target_size:
        raise BpsError("decoded size mismatch")
    if zlib.crc32(out) & 0xFFFFFFFF != target_crc:
        raise BpsError("target CRC mismatch")
    return bytes(out)
