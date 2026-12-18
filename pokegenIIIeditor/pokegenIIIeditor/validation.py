"""Layered validation: structural checks, host-gcc syntax checks, full build."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from . import cparse
from .constants import Constants
from .encounters import EncounterModel
from .graphics import resolve_asset_path
from .project import Project, ProjectError
from .species import (
    GFX_TABLES, INFO_FIELDS, SpeciesModel,
)
from .trainers import PARTY_FIELDS, TrainerModel

# Translation units that exercise every file the editor modifies.
SYNTAX_UNITS = [
    "src/data.c",
    "src/pokemon.c",
    "src/pokemon_icon.c",
    "src/anim_mon_front_pics.c",
    "src/graphics.c",
    "src/pokedex.c",
    "src/pokemon_animation.c",
    "src/battle_anim.c",
    "src/menu.c",
    "src/battle_message.c",
    "src/battle_main.c",
    "src/item_icon.c",
    "src/party_menu.c",
    "src/daycare.c",
]

# Extra defines needed by specific units in the host-gcc harness.
SYNTAX_EXTRA_DEFINES = {
    "src/party_menu.c": ["-DMAP_BATTLE_FRONTIER_BATTLE_PYRAMID_LOBBY=0"],
    "src/daycare.c": ["-DMETLOC_SPECIAL_EGG=0"],
}

# Extra defines needed by the host-gcc harness (the real build gets these
# from generated headers and the preproc tool).
HARNESS_DEFINES = [
    "-D_(x)={x}",
    "-DINCGFX_U8(...)={0}",
    "-DINCGFX_U16(...)={0}",
    "-DINCGFX_U32(...)={0}",
    "-DINCBIN_U8(...)={0}",
    "-DINCBIN_U16(...)={0}",
    "-DINCBIN_U32(...)={0}",
]

STUB_FILES = {
    "map_groups.h": "",
    "constants/layouts.h": "#define LAYOUT_ALTERING_CAVE 0\n",
}

REQUIRED_GFX = ("front", "still_front", "back", "palette", "shiny_palette", "icon", "footprint", "anims")


@dataclass
class Issue:
    severity: str  # "error" | "warning" | "info"
    message: str
    file: str = ""
    line: Optional[int] = None
    check: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class Validator:
    def __init__(self, project: Project):
        self.project = project
        self.issues: list[Issue] = []

    # ------------------------------------------------------------------ run
    def run(self, syntax: bool = True, build: bool = False) -> dict:
        self.issues = []
        constants = Constants(self.project)
        self.constants = constants
        try:
            species = SpeciesModel(self.project, constants)
            if self.project.profile == "expansion":
                self._check_species_expansion(species, constants)
            else:
                self._check_species(species, constants)
        except Exception as exc:  # noqa: BLE001 - report instead of crashing
            self._error(f"species data could not be parsed: {exc}", check="species")
            species = None
        try:
            trainers = TrainerModel(self.project, constants)
            if self.project.profile == "expansion":
                self._check_trainers_expansion(trainers, constants)
            else:
                self._check_trainers(trainers, constants)
        except Exception as exc:  # noqa: BLE001
            self._error(f"trainer data could not be parsed: {exc}", check="trainers")
        try:
            encounters = EncounterModel(self.project, constants)
            self._check_encounters(encounters, constants)
        except Exception as exc:  # noqa: BLE001
            self._error(f"wild encounters could not be parsed: {exc}", check="encounters")
        if syntax:
            if self.project.profile in ("expansion", "firered"):
                self._info("Host C syntax checks are not available for this codebase; "
                           "use the full build", check="syntax")
            else:
                self.issues.extend(run_syntax_checks(self.project))
        if build:
            self.issues.extend(run_make(self.project))
        errors = sum(1 for i in self.issues if i.severity == "error")
        warnings = sum(1 for i in self.issues if i.severity == "warning")
        return {
            "ok": errors == 0,
            "errors": errors,
            "warnings": warnings,
            "issues": [i.to_dict() for i in self.issues],
        }

    # -------------------------------------------------------------- helpers
    def _error(self, msg: str, file: str = "", line: int | None = None, check: str = "") -> None:
        self.issues.append(Issue("error", msg, file, line, check))

    def _warning(self, msg: str, file: str = "", line: int | None = None, check: str = "") -> None:
        self.issues.append(Issue("warning", msg, file, line, check))

    def _info(self, msg: str, check: str = "") -> None:
        self.issues.append(Issue("info", msg, check=check))

    # -------------------------------------------------------------- species
    def _check_species(self, m: SpeciesModel, c: Constants) -> None:
        # Species constants must be unique.
        seen: dict[int, str] = {}
        for name, val in m.species_values.items():
            if name == "SPECIES_NONE" or val is None or m.egg_value is None:
                continue
            if name.endswith("_END") or name == "SPECIES_EGG":
                continue
            if val < m.egg_value:
                if val in seen:
                    self._error(f"duplicate species id {val}: {seen[val]} and {name}",
                                "include/constants/species.h", check="species-ids")
                seen[val] = name
        if m.egg_value is not None and seen and m.egg_value != max(seen) + 1:
            self._warning(
                f"SPECIES_EGG is {m.egg_value} but highest species id is {max(seen)}",
                "include/constants/species.h", check="species-ids")

        type_names = c.types().names()
        ability_names = c.abilities().names()
        item_names = c.items().names()
        growth_names = c.growth_rates().names()
        egg_names = c.egg_groups().names()
        body_names = c.body_colors().names()
        display_seen: dict[str, str] = {}

        for name in m.editable_species():
            d = m.detail(name)
            # --- name
            disp = d.display_name
            if name in m.names:
                if len(disp) > 10:
                    self._error(f"{name}: display name longer than 10 characters",
                                "src/data/text/species_names.h", check="names")
                if disp.upper() in display_seen and display_seen[disp.upper()] != name:
                    self._error(f"{name}: duplicate display name {disp!r}",
                                "src/data/text/species_names.h", check="names")
                display_seen[disp.upper()] = name
            # --- required graphics (only tables this checkout actually has)
            for kind in REQUIRED_GFX:
                rel = GFX_TABLES.get(kind, ("",))[0]
                if rel and not self.project.exists(rel):
                    continue
                if kind not in d.graphics:
                    self._error(f"{name}: missing {kind} table entry", rel, check="graphics")
            for kind, g in d.graphics.items():
                path = g.get("file")
                if path and path.endswith((".png", ".pal")):
                    resolved = resolve_asset_path(self.project, path)
                    if not resolved or not self.project.exists(resolved):
                        self._error(f"{name}: {kind} graphic file missing: {path}",
                                    path, check="graphics-files")
            # --- coords / dex / learnset
            if not d.table_values.get("front_coords"):
                self._error(f"{name}: missing front pic coordinates",
                            "src/data/pokemon_graphics/front_pic_coordinates.h", check="graphics")
            if not d.table_values.get("back_coords"):
                self._error(f"{name}: missing back pic coordinates",
                            "src/data/pokemon_graphics/back_pic_coordinates.h", check="graphics")
            if not d.national_dex:
                self._error(f"{name}: missing National Dex mapping", "src/pokemon.c",
                            check="pokedex")
            if not d.learnset:
                self._error(f"{name}: missing level-up learnset pointer",
                            "src/data/pokemon/level_up_learnset_pointers.h", check="learnsets")
            # --- fields
            for f in INFO_FIELDS:
                if f not in d.info:
                    self._error(f"{name}: species info field .{f} missing",
                                "src/data/pokemon/species_info.h", check="species-info")
            if d.info:
                self._check_info_values(name, d.info, type_names, ability_names,
                                        item_names, growth_names, egg_names, body_names)
            # --- cry
            if d.table_values.get("cry") in (None, ""):
                self._warning(f"{name}: no cry mapping", "src/data/pokemon/cry_ids.h",
                              check="cries")

        # --- duplicate table keys
        for kind, table in m.gfx_tables.items():
            dups = _duplicates(table.keys())
            if dups:
                self._error(f"duplicate {kind} entries: {', '.join(sorted(dups))}",
                            GFX_TABLES[kind][0], check="duplicates")
        for label, table in [
            ("species info", m.info_entries), ("species names", m.names),
            ("icons", m.icon_table), ("icon palettes", m.icon_palette),
        ]:
            dups = _duplicates(table.keys())
            if dups:
                self._error(f"duplicate {label} entries: {', '.join(sorted(dups))}",
                            check="duplicates")

        # --- graphics symbol consistency
        declared = (self.project.read("include/graphics.h")
                    if self.project.exists("include/graphics.h") else "")
        defined = ""
        for rel in ("src/data/graphics/pokemon.h", "src/anim_mon_front_pics.c"):
            if self.project.exists(rel):
                defined += self.project.read(rel)
        for sym in m.gfx_defs:
            if declared and not re.search(rf"\b{re.escape(sym)}\b", declared):
                self._warning(f"graphics symbol not declared in include/graphics.h: {sym}",
                              "include/graphics.h", check="graphics-symbols")
            if defined and not re.search(rf"\b{re.escape(sym)}\b\s*\[", defined):
                self._error(f"graphics symbol not defined: {sym}", check="graphics-symbols")

    def _check_info_values(self, name, info, types, abilities, items, growth, eggs, bodies) -> None:
        def bad(field, msg):
            self._error(f"{name}: .{field} {msg}", "src/data/pokemon/species_info.h",
                        check="species-info")

        for f in ("baseHP", "baseAttack", "baseDefense", "baseSpeed",
                  "baseSpAttack", "baseSpDefense"):
            _check_range(info.get(f, ""), 0, 255, f, bad)
        for f in ("catchRate", "expYield", "eggCycles", "friendship", "safariZoneFleeRate"):
            _check_range(info.get(f, ""), 0, 255, f, bad, self.constants.resolve_numeric)
        for f in ("evYield_HP", "evYield_Attack", "evYield_Defense", "evYield_Speed",
                  "evYield_SpAttack", "evYield_SpDefense"):
            _check_range(info.get(f, ""), 0, 3, f, bad)
        for part in _list_value(info.get("types", "")):
            if part not in types:
                bad("types", f"has unknown type {part}")
        for part in _list_value(info.get("abilities", "")):
            if part not in abilities:
                bad("abilities", f"has unknown ability {part}")
        for f in ("itemCommon", "itemRare"):
            if info.get(f) not in items:
                bad(f, f"has unknown item {info.get(f)}")
        if info.get("growthRate") not in growth:
            bad("growthRate", f"has unknown growth rate {info.get('growthRate')}")
        for part in _list_value(info.get("eggGroups", "")):
            if part not in eggs:
                bad("eggGroups", f"has unknown egg group {part}")
        if info.get("bodyColor") not in bodies:
            bad("bodyColor", f"has unknown body color {info.get('bodyColor')}")

    # -------------------------------------------------------------- trainers
    def _check_species_expansion(self, m: SpeciesModel, c: Constants) -> None:
        # Expansion deliberately reuses ids and display names across forms, and
        # many field values are macros resolved by the C preprocessor, so only
        # file-level integrity is checked here.
        for name in m.editable_species():
            if m.entry_forms.get(name) != "struct":
                continue
            d = m.detail(name)
            for kind, g in d.graphics.items():
                path = g.get("file")
                if path and path.endswith((".png", ".pal")):
                    resolved = resolve_asset_path(self.project, path)
                    if not resolved or not self.project.exists(resolved):
                        self._error(f"{name}: {kind} graphic file missing: {path}",
                                    path, check="graphics-files")
            if not d.graphics.get("front"):
                self._warning(f"{name}: no front sprite", check="graphics")

    # -------------------------------------------------------------- trainers
    def _check_trainers_expansion(self, t: TrainerModel, c: Constants) -> None:
        species = c.species().names()
        items = c.items().names()
        moves = c.moves().names()
        for const, tr in t.trainers.items():
            if const != "TRAINER_NONE" and tr.id is None:
                self._error(f"{const} has no entry in include/constants/opponents.h",
                            "include/constants/opponents.h", check="trainers")
            if len(tr.mons) > 6:
                self._error(f"{const}: party has {len(tr.mons)} Pokémon (max 6)",
                            "src/data/trainers.party", check="trainers")
            for i, mon in enumerate(tr.mons):
                if mon.species not in species:
                    self._error(f"{const} party #{i + 1}: unknown species {mon.species}",
                                "src/data/trainers.party", check="trainers")
                if mon.item not in items:
                    self._error(f"{const} party #{i + 1}: unknown held item {mon.item}",
                                "src/data/trainers.party", check="trainers")
                _check_range(mon.props.get("Level", ""), 1, 100, "Level",
                             lambda fld, msg: self._error(
                                 f"{const} party #{i + 1}: {msg}",
                                 "src/data/trainers.party", check="trainers"))
                for mv in mon.moves:
                    if mv not in moves:
                        self._error(f"{const} party #{i + 1}: unknown move {mv}",
                                    "src/data/trainers.party", check="trainers")

    # -------------------------------------------------------------- trainers
    def _check_trainers(self, t: TrainerModel, c: Constants) -> None:
        species = c.species().names()
        items = c.items().names()
        moves = c.moves().names()
        for const, tr in t.trainers.items():
            if const != "TRAINER_NONE" and tr.id is None:
                self._error(f"{const} has no entry in include/constants/opponents.h",
                            "include/constants/opponents.h", check="trainers")
            if tr.party_symbol and tr.party_symbol not in t.parties:
                self._error(f"{const}: party symbol {tr.party_symbol} not defined",
                            "src/data/trainer_parties.h", check="trainers")
            if len(tr.mons) > 6:
                self._error(f"{const}: party has {len(tr.mons)} Pokémon (max 6)",
                            "src/data/trainer_parties.h", check="trainers")
            ptype = tr.party_type or ""
            allowed = set(PARTY_FIELDS.get(ptype, []))
            for i, mon in enumerate(tr.mons):
                f = mon.fields
                if "species" in allowed and f.get("species") not in species:
                    self._error(f"{const} party #{i + 1}: unknown species {f.get('species')}",
                                "src/data/trainer_parties.h", check="trainers")
                if "lvl" in allowed:
                    _check_range(f.get("lvl", ""), 1, 100, "lvl",
                                 lambda fld, msg: self._error(f"{const} party #{i + 1}: {msg}",
                                                              "src/data/trainer_parties.h",
                                                              check="trainers"))
                if "iv" in allowed:
                    _check_range(f.get("iv", ""), 0, 255, "iv",
                                 lambda fld, msg: self._error(f"{const} party #{i + 1}: {msg}",
                                                              "src/data/trainer_parties.h",
                                                              check="trainers"))
                if "heldItem" in allowed and f.get("heldItem") not in items:
                    self._error(f"{const} party #{i + 1}: unknown held item {f.get('heldItem')}",
                                "src/data/trainer_parties.h", check="trainers")
                if "moves" in allowed:
                    for mv in _list_value(f.get("moves", "")):
                        if mv not in moves:
                            self._error(f"{const} party #{i + 1}: unknown move {mv}",
                                        "src/data/trainer_parties.h", check="trainers")

    # ------------------------------------------------------------ encounters
    def _check_encounters(self, enc: EncounterModel, c: Constants) -> None:
        species = c.species().names()
        for gi, grp in enumerate(enc.groups):
            rates = {f.get("type"): f.get("encounter_rates", []) for f in grp.get("fields", [])}
            for ei, entry in enumerate(grp.get("encounters", [])):
                for mtype in ("land_mons", "water_mons", "rock_smash_mons", "fishing_mons"):
                    if mtype not in entry:
                        continue
                    section = entry[mtype]
                    mons = section.get("mons", [])
                    expected = rates.get(mtype)
                    if expected and len(mons) != len(expected):
                        self._error(
                            f"group {gi} encounter {ei} ({entry.get('map', '?')}): "
                            f"{mtype} has {len(mons)} slots, expected {len(expected)}",
                            "src/data/wild_encounters.json", check="encounters")
                    rate = section.get("encounter_rate", 0)
                    if not 0 <= rate <= 100:
                        self._error(
                            f"group {gi} encounter {ei}: {mtype} encounter_rate {rate} not 0..100",
                            "src/data/wild_encounters.json", check="encounters")
                    for si, mon in enumerate(mons):
                        where = f"group {gi} encounter {ei} ({entry.get('map', '?')}) {mtype} slot {si + 1}"
                        if mon.get("species") not in species:
                            self._error(f"{where}: unknown species {mon.get('species')}",
                                        "src/data/wild_encounters.json", check="encounters")
                        lo, hi = mon.get("min_level"), mon.get("max_level")
                        if not (isinstance(lo, int) and 1 <= lo <= 100):
                            self._error(f"{where}: bad min_level {lo}",
                                        "src/data/wild_encounters.json", check="encounters")
                        if not (isinstance(hi, int) and 1 <= hi <= 100):
                            self._error(f"{where}: bad max_level {hi}",
                                        "src/data/wild_encounters.json", check="encounters")
                        if isinstance(lo, int) and isinstance(hi, int) and lo > hi:
                            self._error(f"{where}: min_level > max_level",
                                        "src/data/wild_encounters.json", check="encounters")


# ---------------------------------------------------------------------------
# Host-gcc syntax checks
# ---------------------------------------------------------------------------

def run_syntax_checks(project: Project) -> list[Issue]:
    gcc = shutil.which("gcc")
    if not gcc:
        return [Issue("info", "gcc not found; skipping C syntax checks", check="syntax")]
    units = [u for u in SYNTAX_UNITS if (project.root / u).is_file()]
    missing = [u for u in SYNTAX_UNITS if u not in units]
    issues: list[Issue] = [
        Issue("warning", f"syntax unit missing: {u}", check="syntax") for u in missing
    ]
    with tempfile.TemporaryDirectory(prefix="pokeedit-syntax-") as td:
        def one(unit: str) -> list[Issue]:
            stubs = Path(td) / (unit.replace("/", "_") + "_stubs")
            stubs.mkdir(parents=True, exist_ok=True)
            for rel, content in STUB_FILES.items():
                p = stubs / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content)
            return _check_unit(gcc, project.root, stubs, unit)

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(8, len(units) or 1)) as pool:
            for result in pool.map(one, units):
                issues.extend(result)
    return issues


def _check_unit(gcc: str, root: Path, stubs: Path, unit: str) -> list[Issue]:
    args = [
        gcc, "-fsyntax-only", "-w",
        "-iquote", "include", "-iquote", ".", "-iquote", "src",
        "-iquote", str(stubs),
        *HARNESS_DEFINES,
        *SYNTAX_EXTRA_DEFINES.get(unit, []),
        unit,
    ]
    for _attempt in range(40):
        proc = subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=180)
        if proc.returncode == 0:
            return [Issue("info", f"C syntax check passed: {unit}", check="syntax")]
        out = proc.stderr + proc.stdout
        m = re.search(r"fatal error: ([^:]+): No such file or directory", out)
        if not m:
            break
        missing = m.group(1).strip()
        target = stubs / missing
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_text("")
    issues = []
    for line in out.splitlines():
        mm = re.match(r"(.+?):(\d+):\d+: error: (.*)", line)
        if mm:
            issues.append(Issue("error", mm.group(3).strip(), mm.group(1), int(mm.group(2)),
                                check="syntax"))
    if not issues:
        issues.append(Issue("error", f"C syntax check failed: {unit}", unit, check="syntax"))
    return issues[:20]


# ---------------------------------------------------------------------------
# Full build
# ---------------------------------------------------------------------------

def toolchain_available(project: Optional[Project] = None) -> bool:
    if shutil.which("arm-none-eabi-gcc"):
        return True
    devkit = os.environ.get("DEVKITARM")
    if devkit and (Path(devkit) / "bin" / "arm-none-eabi-gcc").exists():
        return True
    # Default matching build: agbcc (installed into the project) + arm binutils.
    if project is not None:
        agbcc = project.root / "tools" / "agbcc" / "bin" / "agbcc"
        if agbcc.exists() and shutil.which("arm-none-eabi-as"):
            return True
    return False


def run_make(project: Project, jobs: int | None = None, timeout: int = 900) -> list[Issue]:
    if not toolchain_available(project):
        return [Issue("info",
                      "No ARM toolchain (arm-none-eabi-gcc / DEVKITARM) found; full build skipped",
                      check="build")]
    jobs = jobs or max(1, os.cpu_count() or 1)
    try:
        proc = subprocess.run(
            ["make", f"-j{jobs}"], cwd=project.root, capture_output=True,
            text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return [Issue("error", f"make timed out after {timeout}s", check="build")]
    if proc.returncode == 0:
        return [Issue("info", "Full build succeeded", check="build")]
    issues = []
    for line in (proc.stderr + proc.stdout).splitlines()[-40:]:
        if "error" in line.lower():
            issues.append(Issue("error", line.strip(), check="build"))
    if not issues:
        issues.append(Issue("error", f"make failed with exit code {proc.returncode}",
                            check="build"))
    return issues


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _duplicates(keys) -> set[str]:
    seen, dups = set(), set()
    for k in keys:
        if k in seen:
            dups.add(k)
        seen.add(k)
    return dups


def _list_value(value: str) -> list[str]:
    value = (value or "").strip()
    if value.startswith("{") and value.endswith("}"):
        return [p.strip() for p in cparse.split_top_level(value[1:-1]) if p.strip()]
    return [p.strip() for p in value.split(",") if p.strip()]


def _check_range(value: str, lo: int, hi: int, field: str, report,
                 resolve=None) -> None:
    v = None
    try:
        v = int(str(value), 0)
    except (TypeError, ValueError):
        if resolve is not None:
            v = resolve(str(value))
    if v is None:
        report(field, f"is not an integer: {value!r}")
        return
    if not lo <= v <= hi:
        report(field, f"out of range {lo}..{hi}: {v}")
