"""Species support for pokeemerald-expansion.

Expansion stores species data inline in ``src/data/pokemon/species_info.h``
and its per-generation split headers.  Entries are designated initializers
(``[SPECIES_X] = { ... }``); some forms are macros (``[SPECIES_X] = MACRO(...)``)
and are readable but not field-editable.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from . import cparse
from .constants import Constants
from .project import Project, ProjectError
from .species import SpeciesDetail, SpeciesModel, _list_value

SPECIES_INFO_H = "src/data/pokemon/species_info.h"
SPECIES_INFO_DIR = "src/data/pokemon/species_info"
SPECIES_H = "include/constants/species.h"
GRAPHICS_DATA_H = "src/data/graphics/pokemon.h"
CRIES_H = "include/constants/cries.h"

# Fields the UI edits, all of which exist in the expansion SpeciesInfo struct.
EXPANSION_INFO_FIELDS = [
    "baseHP", "baseAttack", "baseDefense", "baseSpeed", "baseSpAttack",
    "baseSpDefense", "types", "catchRate", "expYield", "evYield_HP",
    "evYield_Attack", "evYield_Defense", "evYield_Speed", "evYield_SpAttack",
    "evYield_SpDefense", "itemCommon", "itemRare", "genderRatio",
    "eggCycles", "friendship", "growthRate", "eggGroups", "abilities",
    "safariZoneFleeRate", "bodyColor", "noFlip",
]

# Fields whose value is wrapped in a project macro.
FIELD_MACROS = {
    "types": ("MON_TYPES", 2),
    "eggGroups": ("MON_EGG_GROUPS", 2),
}


def _macro_list(value: str) -> str:
    """``MON_TYPES(A, B)`` / ``MON_EGG_GROUPS(A)`` -> ``{A, B}`` for display."""
    value = value.strip()
    m = re.match(r"(?:MON_TYPES|MON_EGG_GROUPS)\s*\((.*)\)\s*$", value, re.S)
    if not m:
        return value
    args = [a.strip() for a in cparse.split_top_level(m.group(1)) if a.strip()]
    if len(args) == 1:
        args.append(args[0])
    return "{" + ", ".join(args) + "}"



class ExpansionSpeciesModel(SpeciesModel):
    def __init__(self, project: Project, constants: Optional[Constants] = None):
        super().__init__(project, constants)

    # ================================================================== load
    def reload(self) -> None:
        self.constants = Constants(self.project)
        self.species_raw = dict(self.constants.species_raw)
        self.species_values = dict(self.constants.species_values)
        self.egg_value = self.species_values.get("SPECIES_EGG")
        self.info_entries: dict[str, str] = {}
        self.entry_spans: dict[str, tuple[str, int, int]] = {}
        self.entry_forms: dict[str, str] = {}
        self.names: dict[str, str] = {}
        self.gfx_defs: dict[str, dict] = {}
        self.gfx_tables: dict[str, dict[str, str]] = {k: {} for k in
                                                     ("front", "still_front", "back",
                                                      "palette", "shiny_palette",
                                                      "icon", "footprint", "anims")}
        self.learnset: dict[str, str] = {}
        self.national_dex: dict[str, str] = {}
        self.hoenn_dex: dict[str, str] = {}
        self.cry_names: dict[str, int] = {}
        self.cry_values: dict[int, str] = {}
        self._fields_cache: dict[str, dict[str, str]] = {}
        self._summary_cache: Optional[list[dict]] = None
        self._load_info()
        self._load_cries()
        self._load_graphics()

    def _info_files(self) -> list[str]:
        files = [SPECIES_INFO_H]
        prefix = SPECIES_INFO_DIR + "/"
        try:
            text = self.project.read(SPECIES_INFO_H)
        except ProjectError:
            text = ""
        for m in re.finditer(r'#include\s+"([^"]+)"', text):
            rel = m.group(1)
            if rel.startswith("species_info/gen_") and rel.endswith("_families.h"):
                files.append("src/data/pokemon/" + rel)
        if len(files) == 1:
            # Fall back to whatever split files exist.
            for p in sorted(self.project.root.glob(SPECIES_INFO_DIR + "/gen_*_families.h")):
                files.append(str(p.relative_to(self.project.root)))
        return files

    def _load_info(self) -> None:
        for rel in self._info_files():
            try:
                text = self.project.read(rel)
            except ProjectError:
                continue
            for e in cparse.iter_designated_entries(text):
                if not e.key.startswith("SPECIES_"):
                    continue
                self.info_entries[e.key] = e.value
                self.entry_spans[e.key] = (rel, e.start, e.end)
                self.entry_forms[e.key] = e.form
                if e.form != "struct":
                    continue
                name_m = re.search(r'\.speciesName\s*=\s*_\(\s*"([^"]*)"', e.value)
                if name_m:
                    self.names[e.key] = name_m.group(1)
                nat_m = re.search(r"\.natDexNum\s*=\s*([A-Za-z_]\w*)", e.value)
                if nat_m:
                    self.national_dex[e.key] = nat_m.group(1)

    def _load_cries(self) -> None:
        try:
            raw = self.constants._load_raw(CRIES_H)  # noqa: SLF001
            values = self.constants._load_values(CRIES_H)  # noqa: SLF001
        except Exception:
            return
        for name, val in values.items():
            if name.startswith("CRY_") and val is not None:
                self.cry_names[name] = val
                self.cry_values.setdefault(val, name)

    def _load_graphics(self) -> None:
        text = self.project.read(GRAPHICS_DATA_H)
        for m in re.finditer(
            r"const\s+\w+\s+(g\w+)\[\]\s*=\s*(\w+)\s*\("
            r'\s*"([^"]+)"\s*,\s*"([^"]+)"',
            text,
        ):
            symbol, macro, path, fmt = m.groups()
            if not path.startswith("graphics/pokemon/"):
                continue
            prev = self.gfx_defs.get(symbol)
            # Prefer the non-GBA-style asset when both branches define a symbol.
            if prev is None or ("_gba" in prev["file"] and "_gba" not in path):
                self.gfx_defs[symbol] = {"file": path, "format": fmt, "macro": macro}

    # ================================================================ lookup
    def editable_species(self) -> list[str]:
        return [s for s in self.real_species() if s in self.info_entries]

    def display_name(self, name: str) -> str:
        if name in self.names:
            return self.names[name]
        return name.replace("SPECIES_", "").replace("_", " ").title()

    def sprite_dir(self, name: str) -> Optional[str]:
        g = self.graphics(name)
        for kind in ("front", "still_front", "back"):
            if kind in g and g[kind].get("file"):
                return str(Path(g[kind]["file"]).parent)
        return None

    def _symbol_for(self, fields: dict[str, str], key: str, value: str) -> Optional[str]:
        sym = fields.get(key)
        if sym:
            return sym.strip()
        m = re.search(rf"\b{key.upper()}\s*\(\s*(\w+)\s*\)", value)
        if m:
            return {"FOOTPRINT": "gMonFootprint_"}.get(key.upper(), "") + m.group(1)
        return None

    def graphics(self, name: str) -> dict[str, dict]:
        value = self.info_entries.get(name, "")
        fields = self._fields(name) if value.startswith("{") else {}
        mapping = {
            "front": "frontPic",
            "still_front": "frontPic",
            "anim_front": "frontPic",
            "back": "backPic",
            "palette": "palette",
            "shiny_palette": "shinyPalette",
            "icon": "iconSprite",
        }
        out: dict[str, dict] = {}
        for kind, field in mapping.items():
            sym = self._symbol_for(fields, field, value)
            if not sym:
                continue
            info = dict(self.gfx_defs.get(sym, {}))
            info["symbol"] = sym
            out[kind] = info
        fp = self._symbol_for(fields, "footprint", value)
        if fp:
            info = dict(self.gfx_defs.get(fp, {}))
            info["symbol"] = fp
            out["footprint"] = info
        return out

    def cry_for(self, name: str) -> Optional[int]:
        fields = self._fields(name)
        cry = fields.get("cryId", "")
        return self.cry_names.get(cry) if cry else None

    def _fields(self, name: str) -> dict[str, str]:
        if name in self._fields_cache:
            return self._fields_cache[name]
        value = self.info_entries.get(name, "")
        fields = cparse.parse_struct_fields(value) if value.startswith("{") else {}
        self._fields_cache[name] = fields
        return fields

    def detail(self, name: str) -> SpeciesDetail:
        if name not in self.info_entries:
            raise ProjectError(f"unknown species: {name}")
        raw = self._fields(name)
        info = dict(raw)
        for field in ("types", "eggGroups"):
            if field in info:
                info[field] = _macro_list(info[field])
        if info.get("noFlip") in ("FLIP", "NO_FLIP"):
            info["noFlip"] = "FALSE" if info["noFlip"] == "FLIP" else "TRUE"
        cry = self.cry_for(name)
        return SpeciesDetail(
            const=name,
            name=name,
            dex_id=self.dex_id(name),
            display_name=self.display_name(name),
            info=info,
            graphics=self.graphics(name),
            table_values={
                "national_dex": raw.get("natDexNum", ""),
                "hoenn_dex": "",
                "cry": "" if cry is None else str(cry),
                "icon_palette": raw.get("iconPalIndex", ""),
                "elevation": raw.get("enemyElevation", ""),
                "unknown": "",
                "front_anim_id": raw.get("frontAnimId", ""),
                "anim_delay": "",
                "back_anim": raw.get("backAnimId", ""),
                "front_coords": raw.get("frontPicSize", ""),
                "back_coords": raw.get("backPicSize", ""),
            },
            learnset=self._learnset_summary(raw),
            national_dex=raw.get("natDexNum"),
            hoenn_dex=None,
        )

    @staticmethod
    def _learnset_summary(fields: dict[str, str]) -> str:
        value = fields.get("levelUpLearnset", "")
        if not value:
            return ""
        if not value.strip().startswith("{"):
            return value
        count = len(re.findall(r"LEVEL_UP_MOVE\s*\(", value))
        return f"inline ({count} level-up moves)"

    def summary_list(self) -> list[dict]:
        if self._summary_cache is not None:
            return self._summary_cache
        stat_re = re.compile(
            r"\.(baseHP|baseAttack|baseDefense|baseSpeed|baseSpAttack|baseSpDefense)"
            r"\s*=\s*(\d+)")
        out = []
        for name in self.editable_species():
            value = self.info_entries.get(name, "")
            types = ""
            m = re.search(r"MON_TYPES\s*\(([^)]*)\)", value)
            if m:
                types = "{" + m.group(1).strip() + "}"
            else:
                m = re.search(r"\.types\s*=\s*\{([^}]*)\}", value)
                if m:
                    types = "{" + m.group(1).strip() + "}"
            out.append({
                "const": name,
                "name": self.display_name(name),
                "id": self.dex_id(name),
                "types": types,
                "bst": sum(int(v) for _k, v in stat_re.findall(value)),
                "has_sprites": bool(re.search(r"\.frontPic\s*=", value)),
            })
        self._summary_cache = out
        return out

    # ================================================================== edit
    def update(self, name: str, payload: dict) -> dict:
        if name not in self.info_entries:
            raise ProjectError(f"unknown species: {name}")
        if self.entry_forms.get(name) != "struct":
            raise ProjectError(
                f"{name} is defined by a macro and cannot be edited field by field")
        fields = payload.get("fields") or {}
        fields = {k: v for k, v in fields.items() if str(v).strip() != ""}
        unknown = set(fields) - set(EXPANSION_INFO_FIELDS)
        if unknown:
            raise ProjectError(f"unknown fields: {', '.join(sorted(unknown))}")
        for fname, fval in fields.items():
            err = self._validate_field(fname, fval)
            if err:
                raise ProjectError(f"{fname}: {err}")
        display = payload.get("display_name")
        if display is not None:
            errors = self._validate_display_name(display, allow_existing=name)
            if errors:
                raise ProjectError("; ".join(errors))
        national = payload.get("national_dex")
        if national not in (None, "") and national not in self.constants.national_dex().names():
            raise ProjectError(f"bad National Dex constant: {national}")
        cry = payload.get("cry")
        cry_const = None
        if cry not in (None, ""):
            try:
                cry_const = self.cry_values.get(int(cry))
            except (TypeError, ValueError):
                cry_const = str(cry)
            if not cry_const:
                raise ProjectError(f"unknown cry id: {cry}")

        with self.project.backup_session(f"edit species {name}"):
            def mutate(value: str) -> str:
                for fname, fval in fields.items():
                    new = str(fval).strip()
                    if (fname.startswith("evYield_") and new == "0"
                            and fname not in cparse.parse_struct_fields(value)):
                        continue
                    if fname in FIELD_MACROS:
                        macro, _n = FIELD_MACROS[fname]
                        parts = _list_value(new)
                        new = f"{macro}({', '.join(parts)})"
                    elif fname == "abilities":
                        parts = _list_value(new)
                        if len(parts) == 2:
                            current = _list_value(
                                cparse.parse_struct_fields(value).get("abilities", ""))
                            if len(current) >= 3:
                                parts += current[2:]
                        new = "{" + ", ".join(parts) + "}"
                    value = cparse.set_or_insert_struct_field(value, fname, new)
                if display is not None:
                    value = cparse.set_or_insert_struct_field(
                        value, "speciesName", f'_("{display}")')
                if national not in (None, ""):
                    value = cparse.set_or_insert_struct_field(
                        value, "natDexNum", national)
                if cry_const:
                    value = cparse.set_or_insert_struct_field(
                        value, "cryId", cry_const)
                return value
            self._mutate_entry(name, mutate)
        self.reload()
        return self.detail(name).__dict__

    def _validate_field(self, fname: str, value: str) -> Optional[str]:
        value = str(value).strip()
        if not value:
            return "value cannot be empty"
        numeric = {"baseHP", "baseAttack", "baseDefense", "baseSpeed",
                   "baseSpAttack", "baseSpDefense", "catchRate", "expYield",
                   "eggCycles", "friendship", "safariZoneFleeRate"}
        if fname in numeric or fname.startswith("evYield_"):
            if re.fullmatch(r"-?\d+", value):
                return super()._validate_field(fname, value)
            # Expansion uses config macros and named constants here.
            if re.fullmatch(r"[A-Za-z0-9_ ()?:<>=!&|+\-*/%.]+", value):
                return None
            return "invalid C expression"
        if fname == "abilities":
            parts = _list_value(value)
            if len(parts) not in (2, 3):
                return "expected two or three abilities"
            return next((f"bad ability {p}" for p in parts
                         if p not in self.constants.abilities().names()), None)
        return super()._validate_field(fname, value)

    def _validate_display_name(self, display: str, allow_existing: Optional[str] = None) -> list[str]:
        # Expansion reuses names for forms and allows more than 10 characters.
        if not display:
            return ["display name must not be empty"]
        if len(display) > 20:
            return ["display name must be 1-20 characters"]
        return []

    def _mutate_entry(self, name: str, mutate) -> None:
        rel, start, end = self.entry_spans[name]
        text = self.project.read(rel)
        new_value = mutate(text[start:end])
        self.project.write(rel, cparse.replace_span(text, start, end, new_value))

    # =================================================================== add
    def add(self, payload: dict) -> dict:
        """Clone a template entry, its sprites and graphics definitions."""
        display = (payload.get("display_name") or "").strip().upper()
        suffix = (payload.get("const_suffix") or "").strip().upper()
        template = payload.get("template") or "SPECIES_BULBASAUR"
        errors = self._validate_display_name(display)
        if not suffix:
            suffix = re.sub(r"[^A-Z0-9]+", "_", display).strip("_")
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", suffix or ""):
            errors.append("constant suffix must be A-Z, 0-9 or _")
        const = "SPECIES_" + suffix
        if const in self.species_raw:
            errors.append(f"species constant already exists: {const}")
        if template not in self.info_entries:
            errors.append(f"unknown template: {template}")
        elif self.entry_forms.get(template) != "struct":
            errors.append(f"template {template} is a macro entry")
        tpl_gfx = self.graphics(template) if template in self.info_entries else {}
        if not tpl_gfx.get("front"):
            errors.append(f"template {template} has no front sprite")
        if self.egg_value is None:
            errors.append("SPECIES_EGG is not defined as a number")
        if errors:
            raise ProjectError("; ".join(errors))

        camel = "".join(p.capitalize() for p in suffix.split("_") if p)
        slug = re.sub(r"[^a-z0-9]+", "_", suffix.lower()).strip("_")
        new_dir = f"graphics/pokemon/{slug}"
        if self.project.exists(new_dir):
            raise ProjectError(f"graphics directory already exists: {new_dir}")
        tpl_dir = self.sprite_dir(template)
        if not tpl_dir:
            raise ProjectError(f"cannot determine sprite directory for {template}")

        # Copy every source asset referenced by the template and build new
        # symbol definitions that point at the copies.
        copied = {}
        for sym, info in self.gfx_defs.items():
            path = info["file"]
            if not path.startswith(tpl_dir + "/"):
                continue
            fname = path[len(tpl_dir) + 1:]
            copied[sym] = (fname, info)
        if not copied:
            raise ProjectError(f"no graphic assets found for {template}")

        with self.project.backup_session(f"add species {const}"):
            for _sym, (fname, info) in copied.items():
                self.project.write_bytes(
                    f"{new_dir}/{fname}", self.project.read_bytes(info["file"]))
            self._add_constant(const)
            self._add_entry(const, template, camel, display)
            self._add_graphics_defs(camel, slug, copied)
        self.reload()
        return self.detail(const).__dict__

    def _add_constant(self, const: str) -> None:
        text = self.project.read(SPECIES_H)
        m = re.search(r"^(\s*)SPECIES_CUSTOM_END,\s*$", text, re.M)
        if not m:
            raise ProjectError("could not find SPECIES_CUSTOM_END in species.h")
        text = text[:m.start()] + f"{m.group(1)}{const},\n" + text[m.start():]
        self.project.write(SPECIES_H, text)

    def _add_entry(self, const: str, template: str, camel: str, display: str) -> None:
        rel, start, end = self.entry_spans[template]
        value = self.project.read(rel)[start:end]
        value = cparse.set_or_insert_struct_field(value, "speciesName", f'_("{display}")')
        value = cparse.set_or_insert_struct_field(value, "frontPic", f"gMonFrontPic_{camel}")
        value = cparse.set_or_insert_struct_field(value, "backPic", f"gMonBackPic_{camel}")
        value = cparse.set_or_insert_struct_field(value, "palette", f"gMonPalette_{camel}")
        value = cparse.set_or_insert_struct_field(value, "shinyPalette", f"gMonShinyPalette_{camel}")
        value = cparse.set_or_insert_struct_field(value, "iconSprite", f"gMonIcon_{camel}")
        value = re.sub(r"\bFOOTPRINT\(\w+\)", f"FOOTPRINT({camel})", value)
        for drop in ("formSpeciesIdTable", "formChangeTable"):
            try:
                value = cparse.set_struct_field(value, drop, "NULL")
            except (KeyError, ValueError):
                pass
        text = self.project.read(SPECIES_INFO_H)
        marker = "gSpeciesInfo[]"
        try:
            body_start, body_end = cparse.find_table(text, marker)
        except ValueError:
            raise ProjectError("gSpeciesInfo[] not found")
        body = text[body_start:body_end]
        entry = f"\n    [{const}] = {value},\n"
        body = cparse.insert_before_close(body, len(body), entry)
        self.project.write(SPECIES_INFO_H, text[:body_start] + body + text[body_end:])

    def _add_graphics_defs(self, camel: str, slug: str, copied: dict) -> None:
        text = self.project.read(GRAPHICS_DATA_H)
        if not text.endswith("\n"):
            text += "\n"
        lines = []
        for sym, (_fname, info) in copied.items():
            if not sym.startswith("gMon") or "_" not in sym:
                continue
            kind = sym.rsplit("_", 1)[0]
            new_sym = f"{kind}_{camel}"
            lines.append(
                f'const {_ctype_for(sym)} {new_sym}[] = {info["macro"]}'
                f'("{slug and "graphics/pokemon/" + slug + "/" + _fname}", "{info["format"]}");')
        text += "\n" + "\n".join(lines) + "\n"
        self.project.write(GRAPHICS_DATA_H, text)

    def _add_name_entry(self, const: str, display: str) -> None:  # pragma: no cover
        pass


def _ctype_for(symbol: str) -> str:
    if symbol.startswith("gMonIcon") or symbol.startswith("gMonFootprint"):
        return "u8"
    if symbol.startswith("gMonPalette") or symbol.startswith("gMonShinyPalette"):
        return "u16"
    return "u32"
