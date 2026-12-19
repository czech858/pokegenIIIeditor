"""Ability data editing for master, expansion and FireRed checkouts."""

from __future__ import annotations

import re
from typing import Optional

from . import cparse
from .constants import Constants
from .project import Project, ProjectError

ABILITIES_TEXT_H = "src/data/text/abilities.h"
ABILITIES_INFO_H = "src/data/abilities.h"
ABILITIES_CONST_H = "include/constants/abilities.h"

DEFAULT_NAME_LENGTH = 12


def _string_value(value: str) -> str:
    m = re.search(r'_\(\s*"((?:[^"\\]|\\.)*)"\s*\)', value or "", re.S)
    if not m:
        m = re.search(r'COMPOUND_STRING\(\s*"((?:[^"\\]|\\.)*)"\s*\)', value or "", re.S)
    return m.group(1) if m else ""


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


class AbilityModel:
    def __init__(self, project: Project, constants: Optional[Constants] = None):
        self.project = project
        self.constants = constants or Constants(project)
        self.reload()

    def reload(self) -> None:
        self.constants = Constants(self.project)
        self.profile = self.project.profile
        self.entries: dict[str, str] = {}
        self.spans: dict[str, tuple[int, int]] = {}
        self.names: dict[str, str] = {}
        self.descriptions: dict[str, str] = {}
        self.desc_symbols: dict[str, str] = {}
        self.name_length = self._name_length()
        if self.profile == "expansion":
            self._load_expansion()
        else:
            self._load_classic()

    def _name_length(self) -> int:
        for rel in (ABILITIES_CONST_H, "include/constants/pokemon.h"):
            try:
                text = self.project.read(rel)
            except ProjectError:
                continue
            m = re.search(r"#define\s+ABILITY_NAME_LENGTH\s+(\d+)", text)
            if m:
                return int(m.group(1))
        return DEFAULT_NAME_LENGTH

    # ------------------------------------------------------------------ load
    def _load_expansion(self) -> None:
        text = self.project.read(ABILITIES_INFO_H)
        for e in cparse.iter_designated_entries(text):
            if not e.key.startswith("ABILITY_"):
                continue
            self.entries[e.key] = e.value
            self.spans[e.key] = (e.start, e.end)
            fields = cparse.parse_struct_fields(e.value) if e.form == "struct" else {}
            self.names[e.key] = _string_value(fields.get("name", ""))
            self.descriptions[e.key] = _string_value(fields.get("description", ""))

    def _load_classic(self) -> None:
        text = self.project.read(ABILITIES_TEXT_H)
        try:
            start, end = cparse.find_table(text, "gAbilityNames[")
        except ValueError:
            start = end = 0
        for e in cparse.iter_table_entries(text[start:end]):
            self.names[e.key] = _string_value(e.value)
        try:
            start, end = cparse.find_table(text, "gAbilityDescriptionPointers[")
        except ValueError:
            start = end = 0
        for e in cparse.iter_table_entries(text[start:end]):
            self.desc_symbols[e.key] = e.value.strip()
        for sym in set(self.desc_symbols.values()):
            m = re.search(rf"static const u8 {re.escape(sym)}\[\]\s*=\s*_\(\s*"
                          r'"((?:[^"\\]|\\.)*)"\s*\)\s*;', text, re.S)
            if m:
                self.descriptions[sym] = m.group(1)
        for const, sym in self.desc_symbols.items():
            self.descriptions.setdefault(const, self.descriptions.get(sym, ""))

    # ------------------------------------------------------------------ read
    def summary_list(self) -> list[dict]:
        out = []
        for item in self.constants.abilities().items:
            const = item["name"]
            out.append({
                "const": const,
                "name": self.names.get(const, const.replace("ABILITY_", "").replace("_", " ").title()),
                "description": self.descriptions.get(const, ""),
                "id": item.get("value"),
            })
        return out

    def detail(self, const: str) -> dict:
        if const not in self.names and const not in self.entries:
            raise ProjectError(f"unknown ability: {const}")
        fields: dict[str, str] = {}
        if const in self.entries:
            raw = cparse.parse_struct_fields(self.entries[const])
            fields = {k: v for k, v in raw.items() if k not in ("name", "description")}
        return {
            "const": const,
            "profile": self.profile,
            "name": self.names.get(const, ""),
            "description": self.descriptions.get(const, ""),
            "fields": fields,
            "max_name_length": self.name_length,
        }

    # ------------------------------------------------------------------ edit
    def update(self, const: str, payload: dict) -> dict:
        name = payload.get("name")
        description = payload.get("description")
        fields = payload.get("fields") or {}
        errors = []
        if name is not None:
            if not name:
                errors.append("name must not be empty")
            elif len(name) > self.name_length:
                errors.append(f"name must be at most {self.name_length} characters")
        if description is not None and len(description) > 200:
            errors.append("description must be at most 200 characters")
        if self.profile != "expansion" and fields:
            errors.append("this codebase has no per-ability data fields")
        if errors:
            raise ProjectError("; ".join(errors))
        with self.project.backup_session(f"edit ability {const}"):
            if self.profile == "expansion":
                self._update_expansion(const, name, description, fields)
            else:
                self._update_classic(const, name, description)
        self.reload()
        return self.detail(const)

    def _update_expansion(self, const: str, name, description, fields: dict) -> None:
        if const not in self.spans:
            raise ProjectError(f"no data entry for {const}")
        text = self.project.read(ABILITIES_INFO_H)
        start, end = self.spans[const]
        value = text[start:end]
        if name is not None:
            value = cparse.set_or_insert_struct_field(value, "name", f'_("{_escape(name)}")')
        if description is not None:
            value = cparse.set_or_insert_struct_field(
                value, "description", f'COMPOUND_STRING("{_escape(description)}")')
        for key, val in fields.items():
            if key.startswith(".") or not re.fullmatch(r"[A-Za-z_]\w*", key):
                raise ProjectError(f"bad field name: {key}")
            if key in ("name", "description"):
                continue
            if key == "aiRating":
                try:
                    v = int(val)
                except (TypeError, ValueError):
                    raise ProjectError("aiRating must be an integer")
                if not -128 <= v <= 127:
                    raise ProjectError("aiRating must be -128..127")
                val = str(v)
            value = cparse.set_or_insert_struct_field(value, key, str(val).strip())
        self.project.write(ABILITIES_INFO_H, text[:start] + value + text[end:])

    def _update_classic(self, const: str, name, description) -> None:
        text = self.project.read(ABILITIES_TEXT_H)
        if name is not None:
            text = self._set_table_value(text, "gAbilityNames[", const, f'_("{_escape(name)}")')
        if description is not None:
            sym = self.desc_symbols.get(const)
            if not sym:
                sym = "s" + "".join(p.capitalize() for p in const[8:].split("_")) + "Description"
                text = self._insert_table_entry(
                    text, "gAbilityDescriptionPointers[", f"    [{const}] = {sym},")
                text += f'\nstatic const u8 {sym}[] = _("{_escape(description)}");\n'
                self.desc_symbols[const] = sym
            else:
                m = re.search(rf"(static const u8 {re.escape(sym)}\[\]\s*=\s*_\(\s*)"
                              r'"(?:[^"\\]|\\.)*"(\s*\)\s*;)', text, re.S)
                if not m:
                    raise ProjectError(f"description definition not found: {sym}")
                text = (text[:m.start()] + m.group(1) + f'"{_escape(description)}"'
                        + m.group(2) + text[m.end():])
        self.project.write(ABILITIES_TEXT_H, text)

    def _set_table_value(self, text: str, marker: str, key: str, value: str) -> str:
        start, end = cparse.find_table(text, marker)
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key == key:
                body = cparse.replace_span(body, e.start, e.end, value)
                return text[:start] + body + text[end:]
        raise ProjectError(f"no table entry for {key}")

    def _insert_table_entry(self, text: str, marker: str, entry: str) -> str:
        start, end = cparse.find_table(text, marker)
        body = cparse.insert_before_close(text[start:end], end - start, entry)
        return text[:start] + body + text[end:]

    # =============================================================== creation
    def create(self, payload: dict) -> dict:
        display = (payload.get("display_name") or "").strip()
        suffix = (payload.get("suffix") or "").strip().upper()
        if not suffix:
            suffix = re.sub(r"[^A-Z0-9]+", "_", display.upper()).strip("_")
        const = "ABILITY_" + suffix
        template = payload.get("template") or "ABILITY_STURDY"
        description = payload.get("description") or ""
        share = payload.get("share_effect", True)
        errors = []
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", suffix or ""):
            errors.append("suffix must be A-Z, 0-9 or _")
        if not display:
            errors.append("display name is required")
        elif len(display) > self.name_length:
            errors.append(f"display name must be at most {self.name_length} characters")
        if len(description) > 200:
            errors.append("description must be at most 200 characters")
        if const in self.constants.abilities().names():
            errors.append(f"ability already exists: {const}")
        if template not in self.names and template not in self.entries:
            errors.append(f"unknown template ability: {template}")
        if errors:
            raise ProjectError("; ".join(errors))
        with self.project.backup_session(f"create ability {const}"):
            if self.profile == "expansion":
                self._create_expansion(const, display, description, template)
            else:
                self._create_classic(const, display, description)
            if share:
                self._share_effect(const, template)
        self.reload()
        return self.detail(const)

    def _create_classic(self, const: str, display: str, description: str) -> None:
        text = self.project.read(ABILITIES_CONST_H)
        m = re.search(r"(?m)^#define\s+ABILITIES_COUNT\s+(\d+)\s*$", text)
        if not m:
            raise ProjectError("ABILITIES_COUNT is not a plain number")
        n = int(m.group(1))
        text = (text[:m.start()] + f"#define {const} {n}\n"
                f"#define ABILITIES_COUNT {n + 1}\n" + text[m.end():])
        self.project.write(ABILITIES_CONST_H, text)

        names = self.project.read(ABILITIES_TEXT_H)
        names = self._insert_table_entry(
            names, "gAbilityNames[", f'    [{const}] = _("{_escape(display)}"),')
        sym = "s" + "".join(p.capitalize() for p in const[8:].split("_")) + "Description"
        names = self._insert_table_entry(
            names, "gAbilityDescriptionPointers[", f"    [{const}] = {sym},")
        names += f'\nstatic const u8 {sym}[] = _("{_escape(description)}");\n'
        self.project.write(ABILITIES_TEXT_H, names)

    def _create_expansion(self, const: str, display: str, description: str,
                          template: str) -> None:
        text = self.project.read(ABILITIES_CONST_H)
        m = re.search(r"(?m)^([ \t]*)ABILITIES_COUNT\s*=\s*([^,\n]+),", text)
        if not m:
            raise ProjectError("could not find ABILITIES_COUNT in the ability enum")
        indent = m.group(1)
        text = (text[:m.start()] + f"{indent}{const},\n"
                f"{indent}ABILITIES_COUNT = {const} + 1,\n" + text[m.end():])
        self.project.write(ABILITIES_CONST_H, text)

        info = self.project.read(ABILITIES_INFO_H)
        start, end = cparse.find_table(info, "gAbilitiesInfo[")
        body = info[start:end]
        tpl = self.entries.get(template)
        if not tpl or not tpl.lstrip().startswith("{"):
            raise ProjectError("choose a template ability with a struct entry")
        value = cparse.set_or_insert_struct_field(tpl, "name", f'_("{_escape(display)}")')
        value = cparse.set_or_insert_struct_field(
            value, "description", f'COMPOUND_STRING("{_escape(description)}")')
        body = cparse.insert_before_close(body, len(body), f"    [{const}] = {value},")
        self.project.write(ABILITIES_INFO_H, info[:start] + body + info[end:])

    # ------------------------------------------------------- effect C sharing
    def _c_files(self) -> list[str]:
        if not hasattr(self, "_c_file_list"):
            out = []
            base = self.project.root / "src"
            if base.is_dir():
                for p in sorted(base.rglob("*.c")):
                    rel = str(p.relative_to(self.project.root))
                    if "/build/" in rel or "/tools/" in rel:
                        continue
                    out.append(rel)
            self._c_file_list = out
        return self._c_file_list

    def _c_text(self, rel: str) -> str:
        if not hasattr(self, "_c_cache"):
            self._c_cache: dict[str, str] = {}
        if rel not in self._c_cache:
            self._c_cache[rel] = self.project.read(rel)
        return self._c_cache[rel]

    def effect_spans(self, const: str) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for rel in self._c_files():
            text = self._c_text(rel)
            if not re.search(rf"\b{re.escape(const)}\b", text):
                continue
            cases = []
            for m in re.finditer(rf"(?m)^([ \t]*)case\s+{re.escape(const)}\s*:", text):
                cases.append((m.start(), m.end(), m.group(1)))
            eqs = {}
            for m in re.finditer(
                    rf"([A-Za-z_]\w*(?:\[[^\]]*\])?(?:\.\w+)?)\s*==\s*{re.escape(const)}\b",
                    text):
                eqs[(m.start(), m.end())] = m.group(1)
            for m in re.finditer(
                    rf"\b{re.escape(const)}\s*==\s*([A-Za-z_]\w*(?:\[[^\]]*\])?(?:\.\w+)?)",
                    text):
                eqs[(m.start(), m.end())] = m.group(1)
            if cases or eqs:
                out[rel] = {
                    "cases": cases,
                    "eqs": [(s, e, lhs) for (s, e), lhs in sorted(eqs.items())],
                }
        return out

    def _share_effect(self, new_const: str, template: str) -> None:
        spans = self.effect_spans(template)
        for rel, data in spans.items():
            text = self._c_text(rel)
            edits: list[tuple[int, int, str]] = []
            for start, _end, indent in data["cases"]:
                edits.append((start, start, f"{indent}case {new_const}:\n"))
            for start, end, lhs in data["eqs"]:
                edits.append((start, end,
                              f"({lhs} == {template} || {lhs} == {new_const})"))
            for start, end, new in sorted(edits, reverse=True):
                text = text[:start] + new + text[end:]
            self.project.write(rel, text)
            self._c_cache[rel] = text

    def effect_sites(self, const: str) -> list[dict]:
        sites = []
        for rel, data in self.effect_spans(const).items():
            text = self._c_text(rel)
            for n, (start, end, _indent) in enumerate(data["cases"]):
                sites.append({
                    "id": f"case:{rel}:{n}", "kind": "case", "file": rel,
                    "line": cparse.line_of(text, start),
                    "code": text[start:end].strip(),
                })
            for n, (start, end, lhs) in enumerate(data["eqs"]):
                sites.append({
                    "id": f"eq:{rel}:{n}", "kind": "eq", "file": rel,
                    "line": cparse.line_of(text, start),
                    "code": text[start:end].strip(), "lhs": lhs,
                })
        return sites
