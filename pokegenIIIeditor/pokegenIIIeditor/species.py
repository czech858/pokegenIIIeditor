"""Species model: parsing, editing and adding Pokémon to pokeemerald."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import cparse
from .constants import Constants
from .project import Project, ProjectError

# ---------------------------------------------------------------------------
# File locations
# ---------------------------------------------------------------------------

SPECIES_H = "include/constants/species.h"
SPECIES_INFO_H = "src/data/pokemon/species_info.h"
SPECIES_NAMES_H = "src/data/text/species_names.h"
GRAPHICS_H = "include/graphics.h"
GRAPHICS_DATA_H = "src/data/graphics/pokemon.h"
FRONT_PIC_C = "src/anim_mon_front_pics.c"
POKEMON_C = "src/pokemon.c"
POKEMON_ICON_C = "src/pokemon_icon.c"
POKEMON_ANIMATION_C = "src/pokemon_animation.c"
LEVEL_UP_POINTERS_H = "src/data/pokemon/level_up_learnset_pointers.h"
LEVEL_UP_LEARNSETS_H = "src/data/pokemon/level_up_learnsets.h"
TMHM_LEARNSETS_H = "src/data/pokemon/tmhm_learnsets.h"
TUTOR_LEARNSETS_H = "src/data/pokemon/tutor_learnsets.h"
CRY_IDS_H = "src/data/pokemon/cry_ids.h"
EVOLUTION_H = "src/data/pokemon/evolution.h"

GFX_TABLE_DIR = "src/data/pokemon_graphics"

# kind -> (file, table marker, entry style)
GFX_TABLES = {
    "front": (f"{GFX_TABLE_DIR}/front_pic_table.h", "gMonFrontPicTable[]", "sprite"),
    "still_front": (f"{GFX_TABLE_DIR}/still_front_pic_table.h", "gMonStillFrontPicTable[]", "sprite"),
    "back": (f"{GFX_TABLE_DIR}/back_pic_table.h", "gMonBackPicTable[]", "sprite"),
    "palette": (f"{GFX_TABLE_DIR}/palette_table.h", "gMonPaletteTable[]", "pal"),
    "shiny_palette": (f"{GFX_TABLE_DIR}/shiny_palette_table.h", "gMonShinyPaletteTable[]", "shiny_pal"),
    "footprint": (f"{GFX_TABLE_DIR}/footprint_table.h", "gMonFootprintTable[]", "plain"),
    "anims": (f"{GFX_TABLE_DIR}/front_pic_anims.h", "gMonFrontAnimsPtrTable[]", "plain"),
}

# Sprite assets that make up a species' graphics set.
SPRITE_FILES = {
    "front": "front.png",
    "anim_front": "anim_front.png",
    "back": "back.png",
    "icon": "icon.png",
    "footprint": "footprint.png",
    "palette": "normal.pal",
    "shiny_palette": "shiny.pal",
}

# symbol suffix for each sprite kind
SPRITE_SYMBOLS = {
    "front": "gMonFrontPic_{c}",
    "anim_front": "gMonFrontPic_{c}",
    "back": "gMonBackPic_{c}",
    "icon": "gMonIcon_{c}",
    "footprint": "gMonFootprint_{c}",
    "palette": "gMonPalette_{c}",
    "shiny_palette": "gMonShinyPalette_{c}",
    "still_front": "gMonStillFrontPic_{c}",
}

INFO_FIELDS = [
    "baseHP", "baseAttack", "baseDefense", "baseSpeed", "baseSpAttack",
    "baseSpDefense", "types", "catchRate", "expYield", "evYield_HP",
    "evYield_Attack", "evYield_Defense", "evYield_Speed", "evYield_SpAttack",
    "evYield_SpDefense", "itemCommon", "itemRare", "genderRatio",
    "eggCycles", "friendship", "growthRate", "eggGroups", "abilities",
    "safariZoneFleeRate", "bodyColor", "noFlip",
]

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _'\-\.]*$")
CONST_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


def camel(name: str) -> str:
    """MY_MON -> MyMon (name may or may not carry the SPECIES_ prefix)."""
    if name.startswith("SPECIES_"):
        name = name[len("SPECIES_"):]
    return "".join(p.capitalize() for p in name.split("_") if p)


def slugify(name: str) -> str:
    if name.startswith("SPECIES_"):
        name = name[len("SPECIES_"):]
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def source_asset(path: str) -> str:
    """Map a build artifact path to the checked-in source image/palette.

    FireRed graphics tables point at ``front.4bpp.lz`` / ``normal.gbapal.lz``;
    the editable sources are ``front.png`` / ``normal.pal``.  Emerald and
    expansion paths already name the source file and are returned unchanged.
    """
    m = re.match(r"^(.*)\.(gbapal|4bpp|8bpp|1bpp)(?:\.lz)?$", path)
    if not m:
        return path
    stem, ext = m.groups()
    return stem + (".pal" if ext == "gbapal" else ".png")


@dataclass
class SpeciesDetail:
    const: str
    name: str
    dex_id: Optional[int]
    display_name: str
    info: dict[str, str] = field(default_factory=dict)
    graphics: dict[str, dict] = field(default_factory=dict)
    table_values: dict[str, str] = field(default_factory=dict)
    learnset: Optional[str] = None
    national_dex: Optional[str] = None
    hoenn_dex: Optional[str] = None


class SpeciesModel:
    TEMPLATE_GFX_KINDS = ("front", "still_front", "back", "palette", "shiny_palette",
                          "icon", "footprint", "anims")

    def __new__(cls, project: Project, constants: Optional[Constants] = None):
        if cls is SpeciesModel and getattr(project, "profile", "master") == "expansion":
            from .expansion_species import ExpansionSpeciesModel
            return super().__new__(ExpansionSpeciesModel)
        if cls is SpeciesModel and getattr(project, "profile", "master") == "firered":
            from .firered import FireRedSpeciesModel
            return super().__new__(FireRedSpeciesModel)
        return super().__new__(cls)

    def __init__(self, project: Project, constants: Optional[Constants] = None):
        self.project = project
        self.constants = constants or Constants(project)
        self.reload()

    # ================================================================== load
    def reload(self) -> None:
        # Re-read constants too: the files may have just been edited.
        self.constants = Constants(self.project)
        self.species_raw = dict(self.constants.species_raw)
        self.species_values = dict(self.constants.species_values)
        self.egg_value = self.species_values.get("SPECIES_EGG")
        self.info_entries: dict[str, str] = {}
        self.names: dict[str, str] = {}
        self.gfx_tables: dict[str, dict[str, str]] = {k: {} for k in GFX_TABLES}
        self.gfx_defs: dict[str, dict] = {}
        self.icon_table: dict[str, str] = {}
        self.icon_palette: dict[str, str] = {}
        self.front_coords: dict[str, str] = {}
        self.back_coords: dict[str, str] = {}
        self.elevation: dict[str, str] = {}
        self.unknown: dict[str, str] = {}
        self.front_anim_id: dict[str, str] = {}
        self.anim_delay: dict[str, str] = {}
        self.back_anim: dict[str, str] = {}
        self.cry: dict[str, str] = {}
        self.learnset: dict[str, str] = {}
        self.national_dex: dict[str, str] = {}
        self.hoenn_dex: dict[str, str] = {}
        self._summary_cache: Optional[list[dict]] = None
        self._load_species_info()
        self._load_names()
        self._load_graphics()
        self._load_misc_tables()

    def _load_species_info(self) -> None:
        text = self.project.read(SPECIES_INFO_H)
        start, end = cparse.find_table(text, "gSpeciesInfo[]")
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key.startswith("SPECIES_"):
                self.info_entries[e.key] = e.value

    def _load_names(self) -> None:
        text = self.project.read(SPECIES_NAMES_H)
        start, end = cparse.find_table(text, "gSpeciesNames[][")
        for e in cparse.iter_table_entries(text[start:end]):
            m = re.search(r'_\(\s*"(.*)"\s*\)', e.value, re.S)
            if m:
                self.names[e.key] = m.group(1)

    def _load_graphics(self) -> None:
        for symbol, path, fmt, macro in self._parse_graphics_definitions():
            self.gfx_defs[symbol] = {"file": path, "format": fmt, "macro": macro}
        for kind, (rel, marker, style) in GFX_TABLES.items():
            if not self.project.exists(rel):
                continue
            text = self.project.read(rel)
            try:
                start, end = cparse.find_table(text, marker)
            except ValueError:
                continue
            body = text[start:end]
            if style in ("sprite", "pal", "shiny_pal"):
                for e in cparse.iter_macro_entries(body):
                    if len(e.args) >= 2:
                        self.gfx_tables[kind]["SPECIES_" + e.args[0]] = e.args[1]
            else:
                for e in cparse.iter_table_entries(body):
                    self.gfx_tables[kind][e.key] = e.value.strip()
        if not self.project.exists(POKEMON_ICON_C):
            return
        text = self.project.read(POKEMON_ICON_C)
        start, end = cparse.find_table(text, "gMonIconTable[]")
        for e in cparse.iter_table_entries(text[start:end]):
            self.icon_table[e.key] = e.value.strip()
        start, end = cparse.find_table(text, "gMonIconPaletteIndices[]")
        for e in cparse.iter_table_entries(text[start:end]):
            self.icon_palette[e.key] = e.value.strip()

    def _parse_graphics_definitions(self):
        for rel in (GRAPHICS_DATA_H, FRONT_PIC_C):
            if not self.project.exists(rel):
                continue
            text = self.project.read(rel)
            for m in re.finditer(
                r"const\s+\w+\s+(gMon\w+)\[\]\s*=\s*(\w+)\s*\("
                r'\s*"([^"]+)"(?:\s*,\s*"([^"]+)")?',
                text,
            ):
                yield (m.group(1), source_asset(m.group(3)),
                       m.group(4) or "", m.group(2))

    def _entry(self, text: str, marker: str, key: str) -> Optional[str]:
        try:
            start, end = cparse.find_table(text, marker)
        except ValueError:
            return None
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key == key:
                return e.value.strip()
        return None

    def _load_misc_tables(self) -> None:
        text = self.project.read(POKEMON_C)

        def table_body(source: str, marker: str):
            try:
                start, end = cparse.find_table(source, marker)
            except ValueError:
                return None
            return source[start:end]

        for marker, attr, prefix in [
            ("sSpeciesToNationalPokedexNum", self.national_dex, "NATIONAL_DEX_"),
            ("sSpeciesToHoennPokedexNum", self.hoenn_dex, "HOENN_DEX_"),
        ]:
            body = table_body(text, marker)
            if body is None:
                continue
            for e in cparse.iter_macro_entries(body):
                if e.args:
                    attr["SPECIES_" + e.args[0]] = prefix + e.args[0]
            for e in cparse.iter_table_entries(body):
                m = re.match(r"(SPECIES_\w+)\s*-\s*1", e.key)
                if m:
                    val = e.value.strip()
                    attr[m.group(1)] = val if val.startswith(prefix) else ""

        for marker, attr in [
            ("sMonFrontAnimIdsTable", self.front_anim_id),
            ("sMonAnimationDelayTable", self.anim_delay),
        ]:
            body = table_body(text, marker)
            if body is None:
                continue
            for e in cparse.iter_table_entries(body):
                m = re.match(r"(SPECIES_\w+)\s*-\s*1", e.key)
                if m:
                    attr[m.group(1)] = e.value.strip()

        for rel, marker, attr in [
            (f"{GFX_TABLE_DIR}/front_pic_coordinates.h", "gMonFrontPicCoords[]", self.front_coords),
            (f"{GFX_TABLE_DIR}/back_pic_coordinates.h", "gMonBackPicCoords[]", self.back_coords),
            (f"{GFX_TABLE_DIR}/enemy_mon_elevation.h", "gEnemyMonElevation[NUM_SPECIES]", self.elevation),
            (f"{GFX_TABLE_DIR}/unknown_table.h", "sUnused[]", self.unknown),
        ]:
            if not self.project.exists(rel):
                continue
            body = table_body(self.project.read(rel), marker)
            if body is None:
                continue
            for e in cparse.iter_table_entries(body):
                attr[e.key] = e.value.strip()

        if self.project.exists(POKEMON_ANIMATION_C):
            body = table_body(self.project.read(POKEMON_ANIMATION_C), "sSpeciesToBackAnimSet[]")
            if body is not None:
                for e in cparse.iter_table_entries(body):
                    self.back_anim[e.key] = e.value.strip()

        if not self.project.exists(CRY_IDS_H):
            return
        text = self.project.read(CRY_IDS_H)
        try:
            start, end = cparse.find_table(text, "gSpeciesIdToCryId[]")
        except ValueError:
            start = end = -1
        if start != -1:
            for e in cparse.iter_table_entries(text[start:end]):
                m = re.match(r"SPECIES_(\w+)\s*-\s*(\d+)", e.key)
                if m:
                    # Store by raw index because the runtime offset is unusual.
                    idx = self.species_values.get("SPECIES_" + m.group(1))
                    if idx is not None:
                        self.cry[str(idx - int(m.group(2)))] = e.value.strip()

        if not self.project.exists(LEVEL_UP_POINTERS_H):
            return
        text = self.project.read(LEVEL_UP_POINTERS_H)
        try:
            start, end = cparse.find_table(text, "gLevelUpLearnsets[NUM_SPECIES]")
        except ValueError:
            return
        for e in cparse.iter_table_entries(text[start:end]):
            self.learnset[e.key] = e.value.strip()

    # ================================================================ lookup
    def real_species(self) -> list[str]:
        """Species constants below EGG, sorted by ID, excluding placeholders."""
        out = []
        for name, val in self.species_values.items():
            if name == "SPECIES_NONE" or val is None:
                continue
            if name.startswith("SPECIES_OLD_UNOWN"):
                continue
            if self.egg_value is not None and val < self.egg_value:
                out.append(name)
        out.sort(key=lambda n: (self.species_values[n], n))
        return out

    def editable_species(self) -> list[str]:
        return [s for s in self.real_species() if s in self.info_entries]

    def dex_id(self, name: str) -> Optional[int]:
        return self.species_values.get(name)

    def display_name(self, name: str) -> str:
        return self.names.get(name, name.replace("SPECIES_", "").replace("_", " "))

    def sprite_dir(self, name: str) -> Optional[str]:
        g = self.graphics(name)
        for kind in ("front", "still_front", "back"):
            if kind in g and g[kind].get("file"):
                return str(Path(g[kind]["file"]).parent)
        return None

    def graphics(self, name: str) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for kind, table in self.gfx_tables.items():
            sym = table.get(name)
            if not sym:
                continue
            info = dict(self.gfx_defs.get(sym, {}))
            info["symbol"] = sym
            out[kind] = info
        if name in self.icon_table:
            sym = self.icon_table[name]
            info = dict(self.gfx_defs.get(sym, {}))
            info["symbol"] = sym
            out["icon"] = info
        return out

    def cry_for(self, name: str) -> Optional[int]:
        """Mirror SpeciesToCryId() to get the effective cry index."""
        sid = self.dex_id(name)
        if sid is None:
            return None
        celebi = self.species_values.get("SPECIES_CELEBI")
        treecko = self.species_values.get("SPECIES_TREECKO")
        unown = self.species_values.get("SPECIES_UNOWN")
        if celebi is not None and sid <= celebi - 1:
            return sid
        if treecko is not None and sid < treecko - 1:
            return (unown or 1) - 1
        if treecko is None:
            return 0
        raw = self.cry.get(str(sid - (treecko - 1)))
        return int(raw) if raw is not None else 0

    def detail(self, name: str) -> SpeciesDetail:
        if name not in self.info_entries:
            raise ProjectError(f"unknown species: {name}")
        g = self.graphics(name)
        info = cparse.parse_struct_fields(self.info_entries[name])
        cry = self.cry_for(name)
        return SpeciesDetail(
            const=name,
            name=name,
            dex_id=self.dex_id(name),
            display_name=self.display_name(name),
            info=info,
            graphics=g,
            table_values={
                "national_dex": self.national_dex.get(name, ""),
                "hoenn_dex": self.hoenn_dex.get(name, ""),
                "cry": "" if cry is None else str(cry),
                "icon_palette": self.icon_palette.get(name, ""),
                "elevation": self.elevation.get(name, ""),
                "unknown": self.unknown.get(name, ""),
                "front_anim_id": self.front_anim_id.get(name, ""),
                "anim_delay": self.anim_delay.get(name, ""),
                "back_anim": self.back_anim.get(name, ""),
                "front_coords": self.front_coords.get(name, ""),
                "back_coords": self.back_coords.get(name, ""),
            },
            learnset=self.learnset.get(name),
            national_dex=self.national_dex.get(name),
            hoenn_dex=self.hoenn_dex.get(name),
        )

    def summary_list(self) -> list[dict]:
        if self._summary_cache is not None:
            return self._summary_cache
        out = []
        front = self.gfx_tables["front"]
        for name in self.editable_species():
            info = cparse.parse_struct_fields(self.info_entries.get(name, ""))
            out.append({
                "const": name,
                "name": self.display_name(name),
                "id": self.dex_id(name),
                "types": info.get("types", ""),
                "bst": _bst(info),
                "has_sprites": name in front,
            })
        self._summary_cache = out
        return out

    # ================================================================== edit
    def update(self, name: str, payload: dict) -> dict:
        """Update species-info fields, name, dex mapping and cry."""
        if name not in self.info_entries:
            raise ProjectError(f"unknown species: {name}")
        errors = []
        fields = payload.get("fields") or {}
        unknown = set(fields) - set(INFO_FIELDS)
        if unknown:
            raise ProjectError(f"unknown fields: {', '.join(sorted(unknown))}")
        for fname, fval in fields.items():
            err = self._validate_field(fname, fval)
            if err:
                errors.append(f"{fname}: {err}")
        display = payload.get("display_name")
        if display is not None:
            errors.extend(self._validate_display_name(display, allow_existing=name))
        if errors:
            raise ProjectError("; ".join(errors))

        with self.project.backup_session(f"edit species {name}"):
            if fields:
                self._write_fields(name, fields)
            if display is not None:
                self._write_name(name, display)
            if payload.get("national_dex") is not None or payload.get("hoenn_dex") is not None:
                self._write_dex_mapping(
                    name,
                    payload.get("national_dex"),
                    payload.get("hoenn_dex"),
                )
            if payload.get("cry") not in (None, ""):
                self._write_cry(name, int(payload["cry"]))
        self.reload()
        return self.detail(name).__dict__

    def _validate_field(self, fname: str, value: str) -> Optional[str]:
        value = str(value).strip()
        c = self.constants
        if fname in ("baseHP", "baseAttack", "baseDefense", "baseSpeed",
                     "baseSpAttack", "baseSpDefense"):
            return self._check_numeric(value, 0, 255)
        if fname in ("catchRate", "expYield", "eggCycles", "friendship",
                     "safariZoneFleeRate"):
            return self._check_numeric(value, 0, 255)
        if fname.startswith("evYield_"):
            return self._check_numeric(value, 0, 3)
        if fname == "types":
            parts = _list_value(value)
            if len(parts) != 2:
                return "expected two types"
            return next((f"bad type {p}" for p in parts if p not in c.types().names()), None)
        if fname in ("itemCommon", "itemRare"):
            return None if value in c.items().names() else f"bad item {value}"
        if fname == "growthRate":
            return None if value in c.growth_rates().names() else f"bad growth rate {value}"
        if fname == "eggGroups":
            parts = _list_value(value)
            if len(parts) != 2:
                return "expected two egg groups"
            return next((f"bad egg group {p}" for p in parts if p not in c.egg_groups().names()), None)
        if fname == "abilities":
            parts = _list_value(value)
            if len(parts) != 2:
                return "expected two abilities"
            return next((f"bad ability {p}" for p in parts if p not in c.abilities().names()), None)
        if fname == "bodyColor":
            return None if value in c.body_colors().names() else f"bad body color {value}"
        if fname == "noFlip":
            return None if value in ("TRUE", "FALSE") else "expected TRUE/FALSE"
        if fname == "genderRatio":
            if re.fullmatch(r"(MON_MALE|MON_FEMALE|MON_GENDERLESS|\d+)", value):
                return None
            m = re.fullmatch(r"PERCENT_FEMALE\(\s*(\d+(?:\.\d+)?)\s*\)", value)
            if m and 0 <= float(m.group(1)) <= 100:
                return None
            return "expected PERCENT_FEMALE(0-100), MON_MALE/MON_FEMALE/MON_GENDERLESS or 0-255"
        return f"unknown field {fname}"

    def _check_numeric(self, value: str, lo: int, hi: int) -> Optional[str]:
        v = self.constants.resolve_numeric(value)
        if v is None:
            return "expected an integer"
        if not lo <= v <= hi:
            return f"expected {lo}..{hi}"
        return None

    def _validate_display_name(self, display: str, allow_existing: Optional[str] = None) -> list[str]:
        errors = []
        if not display or len(display) > 10:
            errors.append("display name must be 1-10 characters")
        if not NAME_RE.match(display or ""):
            errors.append("display name has unsupported characters")
        for name, val in self.names.items():
            if name != allow_existing and val.upper() == display.upper():
                errors.append(f"display name already used by {name}")
        return errors

    def _write_fields(self, name: str, fields: dict[str, str]) -> None:
        text = self.project.read(SPECIES_INFO_H)
        start, end = cparse.find_table(text, "gSpeciesInfo[]")
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key != name:
                continue
            newval = e.value
            for fname, fval in fields.items():
                newval = cparse.set_struct_field(newval, fname, str(fval).strip())
            body = cparse.replace_span(body, e.start, e.end, newval)
            break
        else:
            raise ProjectError(f"no species_info entry for {name}")
        self.project.write(SPECIES_INFO_H, text[:start] + body + text[end:])

    def _write_name(self, name: str, display: str) -> None:
        text = self.project.read(SPECIES_NAMES_H)
        start, end = cparse.find_table(text, "gSpeciesNames[][")
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key == name:
                body = cparse.replace_span(body, e.start, e.end, f'_("{display}")')
                break
        else:
            raise ProjectError(f"no name entry for {name}")
        self.project.write(SPECIES_NAMES_H, text[:start] + body + text[end:])

    def _write_dex_mapping(self, name: str, national: Optional[str], hoenn: Optional[str]) -> None:
        text = self.project.read(POKEMON_C)
        if national not in (None, ""):
            if national not in self.constants.national_dex().names() or national == "NATIONAL_DEX_NONE":
                raise ProjectError(f"bad National Dex constant: {national}")
            text = self._set_dex_entry(
                text, "sSpeciesToNationalPokedexNum", "NATIONAL_DEX_", name, national[13:])
        if hoenn not in (None, ""):
            if hoenn in ("HOENN_DEX_NONE", "0"):
                suffix = None
            elif hoenn in self.constants.hoenn_dex().names():
                suffix = hoenn[10:]
            else:
                raise ProjectError(f"bad Hoenn Dex constant: {hoenn}")
            text = self._set_dex_entry(
                text, "sSpeciesToHoennPokedexNum", "HOENN_DEX_", name, suffix)
        self.project.write(POKEMON_C, text)

    def _set_dex_entry(self, text: str, marker: str, prefix: str,
                       species: str, suffix: Optional[str]) -> str:
        start, end = cparse.find_table(text, marker)
        body = text[start:end]
        target = f"{prefix}{suffix}" if suffix else "0"
        for e in cparse.iter_macro_entries(body):
            if e.args and "SPECIES_" + e.args[0] == species:
                newval = f"[{species} - 1] = {target}"
                body = cparse.replace_span(body, e.start, e.end, newval)
                return text[:start] + body + text[end:]
        for e in cparse.iter_table_entries(body):
            m = re.match(r"(SPECIES_\w+)\s*-\s*1", e.key)
            if m and m.group(1) == species:
                body = cparse.replace_span(body, e.start, e.end, target)
                return text[:start] + body + text[end:]
        body = cparse.insert_before_close(
            body, len(body), f"    [{species} - 1] = {target},")
        return text[:start] + body + text[end:]

    def _write_cry(self, name: str, value: int) -> None:
        sid = self.dex_id(name)
        if sid is None:
            raise ProjectError(f"no id for {name}")
        text = self.project.read(CRY_IDS_H)
        start, end = cparse.find_table(text, "gSpeciesIdToCryId[]")
        body = text[start:end]
        idx = sid - 276
        for e in cparse.iter_table_entries(body):
            m = re.match(r"SPECIES_(\w+)\s*-\s*(\d+)", e.key)
            if m and self.species_values.get("SPECIES_" + m.group(1)) is not None:
                if self.species_values["SPECIES_" + m.group(1)] - int(m.group(2)) == idx:
                    body = cparse.replace_span(body, e.start, e.end, str(value))
                    break
        else:
            body = cparse.insert_before_close(
                body, len(body), f"    [SPECIES_{name[8:]} - 276] = {value},")
        self.project.write(CRY_IDS_H, text[:start] + body + text[end:])

    # =================================================================== add
    def add(self, payload: dict) -> dict:
        display = (payload.get("display_name") or "").strip().upper()
        const_suffix = (payload.get("const_suffix") or "").strip().upper()
        template = payload.get("template") or "SPECIES_BULBASAUR"
        errors = self._validate_display_name(display)
        if not const_suffix:
            const_suffix = re.sub(r"[^A-Z0-9]+", "_", display).strip("_")
        if not CONST_RE.match(const_suffix):
            errors.append("constant suffix must be A-Z, 0-9 or _")
        const = "SPECIES_" + const_suffix
        if const in self.species_raw:
            errors.append(f"species constant already exists: {const}")
        if template not in self.info_entries:
            errors.append(f"unknown template: {template}")
        tpl_gfx = self.graphics(template) if template in self.info_entries else {}
        for kind in self.TEMPLATE_GFX_KINDS:
            if kind not in tpl_gfx:
                errors.append(f"template {template} has no {kind} graphics")
        camel_name = camel(const_suffix)
        for prefix in ("gMonFrontPic", "gMonStillFrontPic", "gMonBackPic",
                       "gMonPalette", "gMonShinyPalette", "gMonIcon", "gMonFootprint"):
            if f"{prefix}_{camel_name}" in self.gfx_defs:
                errors.append(f"graphics symbol already exists: {prefix}_{camel_name}")
        if self.egg_value is None:
            errors.append("SPECIES_EGG is not defined as a number")
        slug = slugify(const_suffix)
        if self.project.exists(f"graphics/pokemon/{slug}"):
            errors.append(f"graphics directory already exists: graphics/pokemon/{slug}")
        if errors:
            raise ProjectError("; ".join(errors))

        new_id = self.egg_value
        tpl_camel = camel(template)
        national = payload.get("national_dex") or self.national_dex.get(template)
        hoenn = payload.get("hoenn_dex") or self.hoenn_dex.get(template)
        if not national:
            national = "NATIONAL_DEX_NONE"
        if not hoenn:
            hoenn = "HOENN_DEX_NONE"

        with self.project.backup_session(f"add species {const}"):
            self._copy_template_sprites(template, slug)
            self._add_constant(const, new_id)
            self._add_info_entry(const, template)
            self._add_name_entry(const, display)
            self._add_graphic_symbols(const, camel_name, slug)
            self._add_gfx_table_entries(const, template, camel_name)
            self._add_icon_entries(const, template, camel_name)
            self._add_pokemon_c_entries(const, template, camel_name)
            self._add_learnset_pointer(const, template)
            self._add_tmhm_tutor(const, template)
            self._add_dex_entries(const, national, hoenn)
            self._add_cry_entry(const, template)
        self.reload()
        return self.detail(const).__dict__

    def _copy_template_sprites(self, template: str, slug: str) -> None:
        src_dir = self.sprite_dir(template)
        if not src_dir:
            raise ProjectError(f"cannot determine sprite directory for {template}")
        for fname in SPRITE_FILES.values():
            src = f"{src_dir}/{fname}"
            if not self.project.exists(src):
                raise ProjectError(f"template is missing {src}")
            self.project.write_bytes(
                f"graphics/pokemon/{slug}/{fname}",
                self.project.read_bytes(src),
            )

    def _add_constant(self, const: str, new_id: int) -> None:
        text = self.project.read(SPECIES_H)
        m = re.search(r"^#define\s+SPECIES_EGG\s+(\d+)[ \t]*$", text, re.M)
        if not m:
            raise ProjectError("could not find SPECIES_EGG definition")
        new = (f"#define {const} {new_id}\n"
               f"#define SPECIES_EGG {new_id + 1}")
        text = text[:m.start()] + new + text[m.end():]
        self.project.write(SPECIES_H, text)

    def _add_info_entry(self, const: str, template: str) -> None:
        text = self.project.read(SPECIES_INFO_H)
        start, end = cparse.find_table(text, "gSpeciesInfo[]")
        body = text[start:end]
        tpl_val = None
        for e in cparse.iter_table_entries(body):
            if e.key == template:
                tpl_val = e.value
                break
        if tpl_val is None:
            raise ProjectError(f"template {template} not in species_info")
        entry = f"    [{const}] = {tpl_val},"
        body = cparse.insert_before_close(body, len(body), entry)
        self.project.write(SPECIES_INFO_H, text[:start] + body + text[end:])

    def _add_name_entry(self, const: str, display: str) -> None:
        text = self.project.read(SPECIES_NAMES_H)
        start, end = cparse.find_table(text, "gSpeciesNames[][")
        body = cparse.insert_before_close(
            text[start:end], end - start, f'    [{const}] = _("{display}"),')
        self.project.write(SPECIES_NAMES_H, text[:start] + body + text[end:])

    def _add_graphic_symbols(self, const: str, camel_name: str, slug: str) -> None:
        # include/graphics.h
        text = self.project.read(GRAPHICS_H)
        lines = []
        for kind in ("front", "palette", "back", "shiny_palette", "still_front", "icon", "footprint"):
            lines.append(f"extern const u32 {SPRITE_SYMBOLS[kind].format(c=camel_name)}[];"
                         if kind not in ("icon", "footprint")
                         else f"extern const u8 {SPRITE_SYMBOLS[kind].format(c=camel_name)}[];")
        idx = text.rfind("#endif")
        text = text[:idx] + "\n".join(lines) + "\n\n" + text[idx:]
        self.project.write(GRAPHICS_H, text)

        # src/data/graphics/pokemon.h  (still front, palettes, back, icon, footprint)
        text = self.project.read(GRAPHICS_DATA_H)
        if not text.endswith("\n"):
            text += "\n"
        defs = [
            ("gMonStillFrontPic", "front.png", ".4bpp.lz", "INCGFX_U32", "u32"),
            ("gMonPalette", "normal.pal", ".gbapal.lz", "INCGFX_U32", "u32"),
            ("gMonBackPic", "back.png", ".4bpp.lz", "INCGFX_U32", "u32"),
            ("gMonShinyPalette", "shiny.pal", ".gbapal.lz", "INCGFX_U32", "u32"),
            ("gMonIcon", "icon.png", ".4bpp", "INCGFX_U8", "u8"),
            ("gMonFootprint", "footprint.png", ".1bpp", "INCGFX_U8", "u8"),
        ]
        for prefix, fname, fmt, macro, ctype in defs:
            text += (f'const {ctype} {prefix}_{camel_name}[] = {macro}'
                     f'("graphics/pokemon/{slug}/{fname}", "{fmt}");\n')
        self.project.write(GRAPHICS_DATA_H, text)

        # src/anim_mon_front_pics.c
        text = self.project.read(FRONT_PIC_C)
        if not text.endswith("\n"):
            text += "\n"
        text += (f'const u32 gMonFrontPic_{camel_name}[] = '
                 f'INCGFX_U32("graphics/pokemon/{slug}/anim_front.png", ".4bpp.lz");\n')
        self.project.write(FRONT_PIC_C, text)

    def _add_gfx_table_entries(self, const: str, template: str, camel_name: str) -> None:
        suffix = const[len("SPECIES_"):]
        entries = {
            "front": f"    SPECIES_SPRITE({suffix}, gMonFrontPic_{camel_name}),",
            "still_front": f"    SPECIES_SPRITE({suffix}, gMonStillFrontPic_{camel_name}),",
            "back": f"    SPECIES_SPRITE({suffix}, gMonBackPic_{camel_name}),",
            "palette": f"    SPECIES_PAL({suffix}, gMonPalette_{camel_name}),",
            "shiny_palette": f"    SPECIES_SHINY_PAL({suffix}, gMonShinyPalette_{camel_name}),",
            "footprint": f"    [{const}] = gMonFootprint_{camel_name},",
        }
        for kind, entry in entries.items():
            rel, marker, _style = GFX_TABLES[kind]
            self._append_table_entry(rel, marker, entry)

        # front anims pointer: reuse the template's animation set
        tpl_anims = self.gfx_tables["anims"].get(template)
        if tpl_anims:
            self._append_table_entry(
                GFX_TABLES["anims"][0], GFX_TABLES["anims"][1],
                f"    [{const}] = {tpl_anims},")

        # coordinates / elevation / unknown copied from template
        for rel, marker, table in [
            (f"{GFX_TABLE_DIR}/front_pic_coordinates.h", "gMonFrontPicCoords[]", self.front_coords),
            (f"{GFX_TABLE_DIR}/back_pic_coordinates.h", "gMonBackPicCoords[]", self.back_coords),
            (f"{GFX_TABLE_DIR}/enemy_mon_elevation.h", "gEnemyMonElevation[NUM_SPECIES]", self.elevation),
            (f"{GFX_TABLE_DIR}/unknown_table.h", "sUnused[]", self.unknown),
        ]:
            val = table.get(template, "0")
            self._append_table_entry(rel, marker, f"    [{const}] = {val},")

    def _add_icon_entries(self, const: str, template: str, camel_name: str) -> None:
        text = self.project.read(POKEMON_ICON_C)
        start, end = cparse.find_table(text, "gMonIconTable[]")
        body = cparse.insert_before_close(
            text[start:end], end - start,
            f"    [{const}] = gMonIcon_{camel_name},")
        text = text[:start] + body + text[end:]
        start, end = cparse.find_table(text, "gMonIconPaletteIndices[]")
        pal = self.icon_palette.get(template, "0")
        body = cparse.insert_before_close(
            text[start:end], end - start, f"    [{const}] = {pal},")
        text = text[:start] + body + text[end:]
        self.project.write(POKEMON_ICON_C, text)

    def _add_pokemon_c_entries(self, const: str, template: str, camel_name: str) -> None:
        text = self.project.read(POKEMON_C)
        # front animation id + delay: [SPECIES_X - 1] tables
        for marker, table in [
            ("sMonFrontAnimIdsTable", self.front_anim_id),
            ("sMonAnimationDelayTable", self.anim_delay),
        ]:
            val = table.get(template, "0")
            start, end = cparse.find_table(text, marker)
            body = cparse.insert_before_close(
                text[start:end], end - start,
                f"    [{const} - 1] = {val},")
            text = text[:start] + body + text[end:]
        self.project.write(POKEMON_C, text)

        # back animation set lives in pokemon_animation.c
        val = self.back_anim.get(template, "0")
        rel = POKEMON_ANIMATION_C
        self._append_table_entry(rel, "sSpeciesToBackAnimSet[]", f"    [{const}] = {val},")

    def _add_learnset_pointer(self, const: str, template: str) -> None:
        learnset = self.learnset.get(template)
        if not learnset or learnset == "NULL":
            raise ProjectError(f"template {template} has no level-up learnset")
        self._append_table_entry(LEVEL_UP_POINTERS_H, "gLevelUpLearnsets[NUM_SPECIES]",
                                 f"    [{const}] = {learnset},")

    def _add_tmhm_tutor(self, const: str, template: str) -> None:
        for rel, marker in [
            (TMHM_LEARNSETS_H, "gTMHMLearnsets[NUM_SPECIES]"),
            (TUTOR_LEARNSETS_H, "sTutorLearnsets[]"),
        ]:
            text = self.project.read(rel)
            start, end = cparse.find_table(text, marker)
            body = text[start:end]
            tpl_val = None
            for e in cparse.iter_table_entries(body):
                if e.key == template:
                    tpl_val = e.value
                    break
            if tpl_val is None:
                continue
            entry = f"    [{const}] = {tpl_val},"
            body = cparse.insert_before_close(body, len(body), entry)
            self.project.write(rel, text[:start] + body + text[end:])

    def _add_dex_entries(self, const: str, national: str, hoenn: str) -> None:
        text = self.project.read(POKEMON_C)
        if national in self.constants.national_dex().names() and national != "NATIONAL_DEX_NONE":
            text = self._set_dex_entry(
                text, "sSpeciesToNationalPokedexNum", "NATIONAL_DEX_",
                const, national[13:])
        if hoenn in self.constants.hoenn_dex().names() and hoenn != "HOENN_DEX_NONE":
            text = self._set_dex_entry(
                text, "sSpeciesToHoennPokedexNum", "HOENN_DEX_",
                const, hoenn[10:])
        self.project.write(POKEMON_C, text)

    def _add_cry_entry(self, const: str, template: str) -> None:
        cry = self.cry_for(template)
        if cry is None:
            return
        self._append_table_entry(
            CRY_IDS_H, "gSpeciesIdToCryId[]",
            f"    [{const} - 276] = {cry},")

    # --------------------------------------------------------------- helpers
    def _append_table_entry(self, rel: str, marker: str, entry: str) -> None:
        text = self.project.read(rel)
        start, end = cparse.find_table(text, marker)
        body = cparse.insert_before_close(text[start:end], end - start, entry)
        self.project.write(rel, text[:start] + body + text[end:])


def _bst(info: dict[str, str]) -> int:
    total = 0
    for k in ("baseHP", "baseAttack", "baseDefense", "baseSpeed",
              "baseSpAttack", "baseSpDefense"):
        try:
            total += int(info.get(k, "0"))
        except ValueError:
            pass
    return total


def _list_value(value: str) -> list[str]:
    value = value.strip()
    if value.startswith("{") and value.endswith("}"):
        return [p.strip() for p in cparse.split_top_level(value[1:-1]) if p.strip()]
    return [p.strip() for p in value.split(",") if p.strip()]
