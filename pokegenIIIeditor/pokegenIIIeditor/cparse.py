"""Small, dependency-free helpers for the C data files used by pokeemerald.

The pokeemerald data files are ordinary C: designated initializers, macros,
comments and string literals.  This module intentionally implements only the
pieces the editor needs (brace matching, top-level splitting, struct fields,
table insertion) instead of a full C parser.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator, Optional

_BRACKETS = {"{": "}", "(": ")", "[": "]"}

# Characters/tokens that end a plain run of C text.
_SPECIAL_RE = re.compile(r'[{}()\[\]"\']|//|/\*')


def _skip_ws_comments(text: str, i: int) -> int:
    """Return the next index that is not whitespace or a comment."""
    n = len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j == -1 else j + 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j == -1 else j + 2
        else:
            break
    return i


def _skip_string(text: str, i: int) -> int:
    quote = text[i]
    i += 1
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif c == quote:
            return i + 1
        else:
            i += 1
    return n


def find_matching(text: str, start: int) -> int:
    """Index of the bracket closing the one at ``start`` (-1 when unbalanced)."""
    open_ch = text[start]
    close_ch = _BRACKETS[open_ch]
    depth = 0
    i = start
    n = len(text)
    while i < n:
        m = _SPECIAL_RE.search(text, i)
        if not m:
            return -1
        j = m.start()
        tok = m.group(0)
        if tok == "//":
            k = text.find("\n", j)
            i = n if k == -1 else k + 1
        elif tok == "/*":
            k = text.find("*/", j + 2)
            i = n if k == -1 else k + 2
        elif tok in "\"'":
            i = _skip_string(text, j)
        else:
            if tok == open_ch:
                depth += 1
            elif tok == close_ch:
                depth -= 1
                if depth == 0:
                    return j
            i = j + 1
    return -1


def find_table(text: str, marker: str) -> tuple[int, int]:
    """Locate ``marker ... = {`` and return (body_start, body_end).

    ``body_start`` is the index just after the opening brace and ``body_end``
    is the index of the matching closing brace.  Raises ValueError if missing.
    """
    m = text.find(marker)
    if m == -1:
        raise ValueError(f"marker not found: {marker}")
    eq = text.find("=", m + len(marker))
    if eq == -1:
        raise ValueError(f"no '=' after marker: {marker}")
    brace = text.find("{", eq)
    if brace == -1:
        raise ValueError(f"no initializer after marker: {marker}")
    end = find_matching(text, brace)
    if end == -1:
        raise ValueError(f"unbalanced initializer for marker: {marker}")
    return brace + 1, end


def split_top_level(text: str, sep: str = ",") -> list[str]:
    """Split ``text`` on ``sep`` at bracket depth 0, ignoring comments/strings."""
    parts: list[str] = []
    start = 0
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j == -1 else j + 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j == -1 else j + 2
        elif c in "\"'":
            i = _skip_string(text, i)
        elif c in "{(<[":
            depth += 1
            i += 1
        elif c in "})>]":
            depth -= 1
            i += 1
        elif c == sep and depth == 0:
            parts.append(text[start:i])
            i += 1
            start = i
        else:
            i += 1
    parts.append(text[start:])
    return parts


def find_top_level(text: str, needle: str, start: int = 0) -> int:
    """Find ``needle`` at bracket depth 0 (ignoring comments/strings)."""
    depth = 0
    i = start
    n = len(text)
    while i < n:
        m = _SPECIAL_RE.search(text, i)
        hit = text.find(needle, i)
        if depth == 0 and hit != -1 and (m is None or hit < m.start()):
            return hit
        if m is None:
            return -1
        j = m.start()
        tok = m.group(0)
        if tok == "//":
            k = text.find("\n", j)
            i = n if k == -1 else k + 1
        elif tok == "/*":
            k = text.find("*/", j + 2)
            i = n if k == -1 else k + 2
        elif tok in "\"'":
            i = _skip_string(text, j)
        elif tok in "{(<[":
            depth += 1
            i = j + 1
        elif tok in "})>]":
            depth -= 1
            i = j + 1
        else:
            i = j + 1
    return -1


@dataclass
class TableEntry:
    key: str
    value: str
    start: int  # offset in the table body
    end: int    # offset just past the value


def iter_table_entries(body: str) -> Iterator[TableEntry]:
    """Yield ``[KEY] = value`` entries of a designated-initializer table body."""
    i = 0
    n = len(body)
    while True:
        i = _skip_ws_comments(body, i)
        if i >= n:
            return
        if body[i] != "[":
            # Not a designated initializer: skip to the next top-level comma.
            j = find_top_level(body, ",", i)
            if j == -1:
                return
            i = j + 1
            continue
        close = find_matching(body, i)
        if close == -1:
            return
        key = body[i + 1:close].strip()
        j = _skip_ws_comments(body, close + 1)
        if j >= n or body[j] != "=":
            return
        val_start = _skip_ws_comments(body, j + 1)
        comma = find_top_level(body, ",", val_start)
        if comma == -1:
            val_end = n
            i = n
        else:
            val_end = comma
            i = comma + 1
        yield TableEntry(key, body[val_start:val_end].strip(), val_start, val_end)


@dataclass
class MacroEntry:
    macro: str
    args: list[str]
    start: int
    end: int


def iter_anonymous_braces(body: str) -> Iterator[tuple[int, int]]:
    """Yield (start, end) spans of top-level ``{...}`` initializers."""
    i = 0
    n = len(body)
    while True:
        i = _skip_ws_comments(body, i)
        if i >= n:
            return
        if body[i] == "{":
            end = find_matching(body, i)
            if end == -1:
                return
            yield i, end + 1
            i = end + 1
            j = _skip_ws_comments(body, i)
            if j < n and body[j] == ",":
                i = j + 1
        else:
            j = find_top_level(body, ",", i)
            if j == -1:
                return
            i = j + 1


def iter_macro_entries(body: str) -> Iterator[MacroEntry]:
    """Yield top-level ``MACRO(arg, ...)`` entries of a table body."""
    i = 0
    n = len(body)
    while True:
        i = _skip_ws_comments(body, i)
        if i >= n:
            return
        m = re.match(r"([A-Za-z_]\w*)\s*\(", body[i:])
        if not m:
            j = find_top_level(body, ",", i)
            if j == -1:
                return
            i = j + 1
            continue
        paren = i + m.end() - 1
        close = find_matching(body, paren)
        if close == -1:
            return
        args = [a.strip() for a in split_top_level(body[paren + 1:close])]
        yield MacroEntry(m.group(1), args, i, close + 1)
        j = find_top_level(body, ",", close + 1)
        if j == -1:
            return
        i = j + 1


@dataclass
class DesignatedEntry:
    key: str
    value: str
    start: int  # offset of the value in the source text
    end: int    # offset just past the value
    form: str   # "struct" ({...}), "macro" (MACRO(...)) or "expr"


def iter_designated_entries(text: str) -> Iterator[DesignatedEntry]:
    """Yield line-anchored ``[KEY] = value`` entries of a C table.

    Unlike :func:`iter_table_entries` this does not need the body of an
    enclosing table, so it can walk split headers that contain preprocessor
    conditionals.  Values may be struct initializers, macros or expressions.
    """
    pattern = re.compile(r"(?m)^[ \t]*\[([A-Za-z_]\w*)\][ \t]*=[ \t]*")
    i = 0
    n = len(text)
    while True:
        m = pattern.search(text, i)
        if not m:
            return
        key = m.group(1)
        vstart = _skip_ws_comments(text, m.end())
        if vstart >= n:
            return
        c = text[vstart]
        if c == "{":
            end = find_matching(text, vstart)
            if end == -1:
                return
            yield DesignatedEntry(key, text[vstart:end + 1], vstart, end + 1, "struct")
            i = end + 1
        elif c.isalpha() or c == "_":
            ident = re.match(r"[A-Za-z_]\w*", text[vstart:])
            after = _skip_ws_comments(text, vstart + ident.end())
            if after < n and text[after] == "(":
                end = find_matching(text, after)
                if end == -1:
                    return
                yield DesignatedEntry(key, text[vstart:end + 1], vstart, end + 1, "macro")
                i = end + 1
            else:
                comma = find_top_level(text, ",", vstart)
                vend = comma if comma != -1 else n
                yield DesignatedEntry(key, text[vstart:vend].strip(), vstart, vend, "expr")
                i = vend
        else:
            comma = find_top_level(text, ",", vstart)
            vend = comma if comma != -1 else n
            yield DesignatedEntry(key, text[vstart:vend].strip(), vstart, vend, "expr")
            i = vend


@dataclass
class Field:
    name: str
    value: str
    start: int  # offset of value in the struct body
    end: int


def _skip_directive(text: str, i: int) -> int:
    """Skip a preprocessor line (with backslash continuations) starting at i."""
    n = len(text)
    while i < n:
        j = text.find("\n", i)
        if j == -1:
            return n
        if text[j - 1:j] == "\\":
            i = j + 1
            continue
        return j + 1
    return n


def iter_struct_fields(inner: str) -> Iterator[Field]:
    """Yield ``.name = value`` fields of the text inside a struct initializer."""
    i = 0
    n = len(inner)
    while i < n:
        i = _skip_ws_comments(inner, i)
        if i >= n:
            return
        if inner[i] == "#":
            i = _skip_directive(inner, i)
            continue
        if inner[i] != ".":
            # A bare macro invocation (SHADOW(...), FOOTPRINT(...)) expands to
            # fields and may not be followed by a comma. Skip just the macro.
            m = re.match(r"[A-Za-z_]\w*", inner[i:])
            if m:
                after = _skip_ws_comments(inner, i + m.end())
                if after < n and inner[after] == "(":
                    end = find_matching(inner, after)
                    if end == -1:
                        return
                    i = end + 1
                    j = _skip_ws_comments(inner, i)
                    if j < n and inner[j] == ",":
                        i = j + 1
                    continue
            # Skip anything unexpected up to the next top-level comma.
            j = find_top_level(inner, ",", i)
            if j == -1:
                return
            i = j + 1
            continue
        m = re.match(r"\.([A-Za-z_]\w*)", inner[i:])
        if not m:
            return
        name = m.group(1)
        j = _skip_ws_comments(inner, i + m.end())
        if j >= n or inner[j] != "=":
            return
        val_start = _skip_ws_comments(inner, j + 1)
        comma = find_top_level(inner, ",", val_start)
        if comma == -1:
            val_end = n
            i = n
        else:
            val_end = comma
            i = comma + 1
        yield Field(name, inner[val_start:val_end].strip(), val_start, val_end)


def parse_struct_fields(value: str) -> dict[str, str]:
    """Parse a ``{ .a = ..., .b = ... }`` initializer into a dict."""
    value = value.strip()
    if not value.startswith("{"):
        return {}
    end = find_matching(value, 0)
    if end == -1:
        return {}
    inner = value[1:end]
    return {f.name: f.value for f in iter_struct_fields(inner)}


def set_struct_field(value: str, name: str, new_value: str) -> str:
    """Return ``value`` with the struct field ``name`` replaced."""
    value = value.strip()
    if not value.startswith("{"):
        raise ValueError("not a struct initializer")
    end = find_matching(value, 0)
    inner = value[1:end]
    for f in iter_struct_fields(inner):
        if f.name == name:
            inner = inner[:f.start] + new_value + inner[f.end:]
            return "{" + inner + value[end:]
    raise KeyError(name)


def set_or_insert_struct_field(value: str, name: str, new_value: str) -> str:
    """Like :func:`set_struct_field`, but appends the field when it is absent."""
    try:
        return set_struct_field(value, name, new_value)
    except KeyError:
        pass
    value = value.strip()
    end = find_matching(value, 0)
    inner = value[1:end]
    stripped = inner.rstrip()
    if stripped and not stripped.endswith(","):
        stripped += ","
    inner = stripped + f"\n        .{name} = {new_value},\n    "
    return "{" + inner + value[end:]


def insert_before_close(text: str, close_idx: int, snippet: str) -> str:
    """Insert ``snippet`` before the bracket at ``close_idx``.

    A missing comma after the previous element is added automatically, which
    matters for tables whose last entry has no trailing comma.
    """
    head = text[:close_idx]
    tail = text[close_idx:]
    stripped = head.rstrip()
    trailing_ws = head[len(stripped):]
    if stripped and stripped[-1] not in "{,":
        stripped += ","
    return stripped + "\n" + snippet + "\n" + tail


def replace_span(text: str, start: int, end: int, new: str) -> str:
    return text[:start] + new + text[end:]


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def strip_comments(text: str) -> str:
    """Remove C comments, preserving strings and line structure."""
    out = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("//", i):
            j = text.find("\n", i)
            if j == -1:
                break
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            chunk = text[i:(n if j == -1 else j + 2)]
            out.append("\n" * chunk.count("\n"))
            i = n if j == -1 else j + 2
        elif text[i] in "\"'":
            j = _skip_string(text, i)
            out.append(text[i:j])
            i = j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)
