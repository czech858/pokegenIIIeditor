"""Create new constant entries and their related engine data.

Each dropdown group in the Pokémon editor can be extended.  A creator edits
the constant header and every table that is indexed by that constant,
cloning a template entry where a full record is required.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from . import cparse
from .constants import Constants
from .items import get_item_detail
from .project import Project, ProjectError
from .species import SpeciesModel, camel

POKEMON_CONSTANTS_H = "include/constants/pokemon.h"
ABILITIES_CONSTANTS_H = "include/constants/abilities.h"
ITEMS_CONSTANTS_H = "include/constants/items.h"
MOVES_CONSTANTS_H = "include/constants/moves.h"
POKEDEX_CONSTANTS_H = "include/constants/pokedex.h"
ABILITY_NAMES_H = "src/data/text/abilities.h"
ITEM_DATA_H = "src/data/items.h"
ITEM_ICON_H = "src/data/item_icon_table.h"
ITEM_EFFECTS_H = "src/data/pokemon/item_effects.h"
MOVE_DATA_H = "src/data/battle_moves.h"
MOVE_NAMES_H = "src/data/text/move_names.h"
MOVE_DESCRIPTIONS_H = "src/data/text/move_descriptions.h"
CONTEST_MOVES_H = "src/data/contest_moves.h"
BATTLE_ANIM_SCRIPTS_S = "data/battle_anim_scripts.s"
POKEDEX_ENTRIES_H = "src/data/pokemon/pokedex_entries.h"
POKEDEX_TEXT_H = "src/data/pokemon/pokedex_text.h"
POKEDEX_ORDERS_H = "src/data/pokemon/pokedex_orders.h"
BATTLE_MAIN_C = "src/battle_main.c"
BATTLE_MESSAGE_C = "src/battle_message.c"
SUMMARY_SCREEN_C = "src/pokemon_summary_screen.c"
MENU_C = "src/menu.c"
POKEDEX_C = "src/pokedex.c"
UNION_ROOM_H = "src/data/union_room.h"
POKEMON_C = "src/pokemon.c"
EXPERIENCE_TABLES_H = "src/data/pokemon/experience_tables.h"
TUTOR_CONSTANTS_H = "include/constants/party_menu.h"
TUTOR_LEARNSETS_H = "src/data/pokemon/tutor_learnsets.h"
TMHM_CONSTANTS_H = "include/constants/tms_hms.h"
GRAPHICS_H = "include/graphics.h"

SUFFIX_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


@dataclass
class CreatorField:
    name: str
    label: str
    type: str = "text"          # text | int | select | species | bool
    default: Any = None
    required: bool = False
    options: Optional[str] = None   # constants-group id for select
    min: Optional[int] = None
    max: Optional[int] = None
    help: str = ""

    def to_json(self) -> dict:
        return {
            "name": self.name, "label": self.label, "type": self.type,
            "default": self.default, "required": self.required,
            "options": self.options, "min": self.min, "max": self.max,
            "help": self.help,
        }


@dataclass
class CreatorSpec:
    group: str
    label: str
    fields: list[CreatorField] = field(default_factory=list)
    notes: str = ""

    def to_json(self) -> dict:
        return {"group": self.group, "label": self.label,
                "fields": [f.to_json() for f in self.fields], "notes": self.notes}


def _f(name, label, **kw) -> CreatorField:
    return CreatorField(name, label, **kw)


def specs() -> dict[str, CreatorSpec]:
    return {
        "types": CreatorSpec("types", "New type", [
            _f("suffix", "Constant suffix", required=True, help="TYPE_<SUFFIX>"),
            _f("display_name", "Display name", help="max 6 characters"),
            _f("template", "Template type", type="select", options="types",
               default="TYPE_NORMAL"),
        ], "Adds the constant, name and neutral engine-table entries."),
        "abilities": CreatorSpec("abilities", "New ability", [
            _f("suffix", "Constant suffix", required=True, help="ABILITY_<SUFFIX>"),
            _f("display_name", "Display name", help="max 12 characters"),
            _f("description", "Description", default="No special ability."),
        ], "The ability has no battle effect until you add one in the C code."),
        "items": CreatorSpec("items", "New item", [
            _f("suffix", "Constant suffix", required=True, help="ITEM_<SUFFIX>"),
            _f("display_name", "Display name", help="max 12 characters"),
            _f("template", "Template item", type="select", options="items",
               default="ITEM_NONE", help="source of icon, effect and defaults"),
            _f("description", "Description"),
            _f("price", "Price", type="int", min=0, max=65535),
            _f("pocket", "Bag pocket", type="select", options="item_pockets"),
            _f("type", "Item use type", type="select", options="item_use_types"),
            _f("holdEffect", "Hold effect (C constant)"),
            _f("holdEffectParam", "Hold effect parameter", type="int", min=0, max=255),
            _f("battleUsage", "Battle usage", type="int", min=0, max=255),
            _f("secondaryId", "Secondary id", type="int", min=0, max=255),
            _f("importance", "Important item", type="bool"),
            _f("fieldUseFunc", "Field use function"),
            _f("battleUseFunc", "Battle use function"),
        ], "Clones the template's icon and held effect. Berries, Poké Balls and TM/HM pockets are reserved for their own creators."),
        "moves": CreatorSpec("moves", "New move", [
            _f("suffix", "Constant suffix", required=True, help="MOVE_<SUFFIX>"),
            _f("display_name", "Display name", help="max 12 characters"),
            _f("template", "Template move", type="select", options="moves",
               default="MOVE_POUND", help="source of the animation and defaults"),
            _f("effect", "Effect", type="select", options="move_effects"),
            _f("power", "Power", type="int", min=0, max=255),
            _f("type", "Type", type="select", options="types"),
            _f("accuracy", "Accuracy", type="int", min=0, max=255),
            _f("pp", "PP", type="int", min=0, max=255),
            _f("secondaryEffectChance", "Secondary effect chance", type="int", min=0, max=255),
            _f("target", "Target", type="select", options="move_targets"),
            _f("priority", "Priority", type="int", min=-128, max=127),
            _f("flags", "Flags (C expression)", help="e.g. FLAG_MAKES_CONTACT | FLAG_PROTECT_AFFECTED"),
            _f("contest_effect", "Contest effect", type="select", options="contest_effects"),
            _f("contest_category", "Contest category", type="select", options="contest_categories"),
            _f("description", "Move description"),
            _f("add_tm", "Create a TM for this move", type="bool"),
            _f("add_tutor", "Add to the move tutor list", type="bool"),
        ], "Clones the template's animation and can create a TM item and a tutor entry."),
        "growth_rates": CreatorSpec("growth_rates", "New growth rate", [
            _f("suffix", "Constant suffix", required=True, help="GROWTH_<SUFFIX>"),
            _f("template", "Experience curve", type="select", options="growth_rates",
               default="GROWTH_MEDIUM_FAST"),
        ], "Clones the selected experience curve."),
        "egg_groups": CreatorSpec("egg_groups", "New egg group", [
            _f("suffix", "Constant suffix", required=True, help="EGG_GROUP_<SUFFIX>"),
        ]),
        "body_colors": CreatorSpec("body_colors", "New body colour", [
            _f("suffix", "Constant suffix", required=True, help="BODY_COLOR_<SUFFIX>"),
        ]),
        "national_dex": CreatorSpec("national_dex", "New National Dex entry", [
            _f("suffix", "Constant suffix", required=True, help="NATIONAL_DEX_<SUFFIX>"),
            _f("category", "Category", default="CUSTOM"),
            _f("height", "Height", type="int", default=10, min=0, max=255),
            _f("weight", "Weight", type="int", default=100, min=0, max=65535),
            _f("description", "Dex description"),
            _f("context_species", "Assign to species", type="species"),
        ], "Adds a Pokédex entry and (optionally) maps the selected species to it."),
        "hoenn_dex": CreatorSpec("hoenn_dex", "New Hoenn Dex entry", [
            _f("suffix", "Constant suffix", required=True, help="HOENN_DEX_<SUFFIX>"),
            _f("national_target", "National Dex number", type="select",
               options="national_dex", default="NATIONAL_DEX_BULBASAUR"),
            _f("context_species", "Assign to species", type="species"),
        ], "Adds a Hoenn Dex slot and (optionally) maps the selected species to it."),
    }


class CreatorModel:
    def __init__(self, project: Project, constants: Optional[Constants] = None,
                 species: Optional[SpeciesModel] = None):
        self.project = project
        self.constants = constants or Constants(project)
        self.species = species or SpeciesModel(project, self.constants)

    # ------------------------------------------------------------------ API
    def specs(self) -> dict[str, dict]:
        if getattr(self.project, "profile", "master") != "master":
            return {}
        return {k: v.to_json() for k, v in specs().items()}

    def create(self, group: str, payload: dict) -> dict:
        if getattr(self.project, "profile", "master") != "master":
            raise ProjectError(
                "creating new constant entries is not supported for this "
                "codebase yet; edit the existing entry instead")
        handler = getattr(self, f"_create_{group}", None)
        if handler is None:
            raise ProjectError(f"creating entries is not supported for {group}")
        spec = specs()[group]
        suffix = (payload.get("suffix") or "").strip().upper()
        if not suffix:
            suffix = re.sub(r"[^A-Z0-9]+", "_",
                            (payload.get("display_name") or "").upper()).strip("_")
        if not SUFFIX_RE.match(suffix or ""):
            raise ProjectError("suffix must be A-Z, 0-9 or _")
        payload = dict(payload)
        payload["suffix"] = suffix
        with self.project.backup_session(f"create {group} {suffix}"):
            result = handler(payload)
        self.constants = Constants(self.project)
        result.setdefault("group", group)
        result.setdefault("files", [])
        return result

    # -------------------------------------------------------------- helpers
    def _group_const(self, gid: str, suffix: str) -> str:
        prefix = {
            "types": "TYPE_", "abilities": "ABILITY_", "items": "ITEM_",
            "moves": "MOVE_", "growth_rates": "GROWTH_", "egg_groups": "EGG_GROUP_",
            "body_colors": "BODY_COLOR_", "national_dex": "NATIONAL_DEX_",
            "hoenn_dex": "HOENN_DEX_",
        }[gid]
        return prefix + suffix

    def _check_new(self, gid: str, const: str) -> None:
        group = getattr(self.constants, gid)()
        if const in {i["name"] for i in group.items}:
            raise ProjectError(f"{const} already exists")

    def _display(self, payload: dict, suffix: str, limit: int) -> str:
        name = (payload.get("display_name") or suffix.replace("_", " ")).strip()
        if len(name) > limit:
            raise ProjectError(f"display name is longer than {limit} characters")
        if any(ord(c) > 126 for c in name):
            raise ProjectError("display name must be ASCII")
        return name

    def _append_table_entry(self, rel: str, marker: str, entry: str) -> None:
        text = self.project.read(rel)
        start, end = cparse.find_table(text, marker)
        body = cparse.insert_before_close(text[start:end], end - start, entry)
        self.project.write(rel, text[:start] + body + text[end:])

    def _entry_value(self, rel: str, marker: str, key: str) -> Optional[str]:
        text = self.project.read(rel)
        start, end = cparse.find_table(text, marker)
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key == key:
                return e.value
        return None

    # ================================================================ simple
    def _create_egg_groups(self, p: dict) -> dict:
        suffix = p["suffix"]
        const = self._group_const("egg_groups", suffix)
        self._check_new("egg_groups", const)
        values = [i["value"] for i in self.constants.egg_groups().items if i["value"] is not None]
        new = max(values) + 1
        text = self.project.read(POKEMON_CONSTANTS_H)
        m = list(re.finditer(r"^#define\s+EGG_GROUP_\w+\s+\d+[ \t]*$", text, re.M))[-1]
        text = text[:m.end()] + f"\n#define {const} {new}" + text[m.end():]
        self.project.write(POKEMON_CONSTANTS_H, text)
        return {"const": const, "message": f"Added egg group {const} = {new}",
                "files": [POKEMON_CONSTANTS_H]}

    def _create_body_colors(self, p: dict) -> dict:
        suffix = p["suffix"]
        const = self._group_const("body_colors", suffix)
        self._check_new("body_colors", const)
        values = [i["value"] for i in self.constants.body_colors().items if i["value"] is not None]
        new = max(values) + 1
        text = self.project.read(POKEMON_CONSTANTS_H)
        m = list(re.finditer(r"^#define\s+BODY_COLOR_\w+\s+\d+[ \t]*$", text, re.M))[-1]
        text = text[:m.end()] + f"\n#define {const} {new}" + text[m.end():]
        self.project.write(POKEMON_CONSTANTS_H, text)
        return {"const": const, "message": f"Added body colour {const} = {new}",
                "files": [POKEMON_CONSTANTS_H]}

    # ============================================================ growth rate
    def _create_growth_rates(self, p: dict) -> dict:
        suffix = p["suffix"]
        const = self._group_const("growth_rates", suffix)
        self._check_new("growth_rates", const)
        values = [i["value"] for i in self.constants.growth_rates().items if i["value"] is not None]
        new = max(values) + 1
        template = p.get("template") or "GROWTH_MEDIUM_FAST"
        tpl_val = next((i["value"] for i in self.constants.growth_rates().items
                        if i["name"] == template), None)
        if tpl_val is None:
            raise ProjectError(f"unknown template growth rate: {template}")
        text = self.project.read(POKEMON_CONSTANTS_H)
        m = list(re.finditer(r"^#define\s+GROWTH_\w+\s+\d+[ \t]*$", text, re.M))[-1]
        text = text[:m.end()] + f"\n#define {const} {new}" + text[m.end():]
        self.project.write(POKEMON_CONSTANTS_H, text)

        # clone the template experience row
        text = self.project.read(EXPERIENCE_TABLES_H)
        start, end = cparse.find_table(text, "gExperienceTables[][MAX_LEVEL + 1]")
        body = text[start:end]
        rows = list(cparse.iter_anonymous_braces(body))
        if tpl_val >= len(rows):
            raise ProjectError("experience table layout is unexpected")
        s, e = rows[tpl_val]
        raw = body[s:e]
        raw = re.sub(r"//.*", f"// {suffix.title().replace('_', ' ')}", raw, count=1)
        body = cparse.insert_before_close(body, len(body), "    " + raw.strip())
        self.project.write(EXPERIENCE_TABLES_H, text[:start] + body + text[end:])
        return {"const": const, "message": f"Added growth rate {const} = {new} (curve cloned from {template})",
                "files": [POKEMON_CONSTANTS_H, EXPERIENCE_TABLES_H]}

    # ================================================================ ability
    def _create_abilities(self, p: dict) -> dict:
        suffix = p["suffix"]
        const = self._group_const("abilities", suffix)
        self._check_new("abilities", const)
        count_raw = self.constants._load_raw(ABILITIES_CONSTANTS_H)  # noqa: SLF001
        count = int(count_raw.get("ABILITIES_COUNT", "78"))
        new = count
        text = self.project.read(ABILITIES_CONSTANTS_H)
        m = re.search(r"^#define\s+ABILITIES_COUNT\s+\d+[ \t]*$", text, re.M)
        last = list(re.finditer(r"^#define\s+ABILITY_\w+\s+\d+[ \t]*$", text, re.M))[-1]
        text = (text[:last.end()] + f"\n#define {const} {new}" + text[last.end():])
        text = re.sub(r"^(#define\s+ABILITIES_COUNT)\s+\d+", rf"\1 {new + 1}", text, flags=re.M)
        self.project.write(ABILITIES_CONSTANTS_H, text)

        name = self._display(p, suffix, 12)
        desc = (p.get("description") or "No special ability.").strip()
        camel_name = camel(suffix)
        text = self.project.read(ABILITY_NAMES_H)
        anchor = "const u8 gAbilityNames[ABILITIES_COUNT]"
        if anchor not in text:
            raise ProjectError("could not find gAbilityNames")
        desc_sym = f"s{camel_name}Description"
        desc_line = f'static const u8 {desc_sym}[] = _("{_cstr(desc)}");\n\n'
        text = text.replace(anchor, desc_line + anchor, 1)
        start, end = cparse.find_table(text, "gAbilityNames[ABILITIES_COUNT]")
        body = cparse.insert_before_close(
            text[start:end], end - start, f'    [{const}] = _("{_cstr(name)}"),')
        text = text[:start] + body + text[end:]
        start, end = cparse.find_table(text, "gAbilityDescriptionPointers[ABILITIES_COUNT]")
        body = cparse.insert_before_close(
            text[start:end], end - start, f"    [{const}] = {desc_sym},")
        text = text[:start] + body + text[end:]
        self.project.write(ABILITY_NAMES_H, text)
        return {"const": const,
                "message": f"Added ability {const} (no battle effect yet)",
                "files": [ABILITIES_CONSTANTS_H, ABILITY_NAMES_H]}

    # =================================================================== type
    def _create_types(self, p: dict) -> dict:
        suffix = p["suffix"]
        const = self._group_const("types", suffix)
        self._check_new("types", const)
        template = p.get("template") or "TYPE_NORMAL"
        if template not in self.constants.types().names():
            raise ProjectError(f"unknown template type: {template}")
        n_types = int(self.constants._load_raw(POKEMON_CONSTANTS_H)  # noqa: SLF001
                      .get("NUMBER_OF_MON_TYPES", "18"))
        new = n_types
        name = self._display(p, suffix, 6).upper()

        text = self.project.read(POKEMON_CONSTANTS_H)
        last = list(re.finditer(r"^#define\s+TYPE_\w+\s+\d+[ \t]*$", text, re.M))[-1]
        text = text[:last.end()] + f"\n#define {const} {new}" + text[last.end():]
        text = re.sub(r"^(#define\s+NUMBER_OF_MON_TYPES)\s+\d+", rf"\1 {new + 1}",
                      text, flags=re.M)
        self.project.write(POKEMON_CONSTANTS_H, text)

        # gTypeNames
        self._append_table_entry(
            BATTLE_MAIN_C, "gTypeNames[NUMBER_OF_MON_TYPES]",
            f'    [{const}] = _("{_cstr(name)}"),')

        # "a X move" table
        text = self.project.read(BATTLE_MESSAGE_C)
        start, end = cparse.find_table(text, "sATypeMove_Table[NUMBER_OF_MON_TYPES]")
        body = cparse.insert_before_close(
            text[start:end], end - start,
            f'    [{const}] = _("a {_cstr(name)} move")')
        self.project.write(BATTLE_MESSAGE_C, text[:start] + body + text[end:])

        # OAM palette
        self._append_table_entry(
            SUMMARY_SCREEN_C, "sMoveTypeToOamPaletteNum[NUMBER_OF_MON_TYPES + CONTEST_CATEGORIES_COUNT]",
            f"    [{const}] = {self._template_type_value(SUMMARY_SCREEN_C, 'sMoveTypeToOamPaletteNum', template)},")

        # menu info icon offsets
        self._append_table_entry(
            MENU_C, "sMenuInfoIcons[]",
            f"    [{const} + 1] = {self._template_menu_icon(template)},")

        # pokedex search ids (positional)
        text = self.project.read(POKEDEX_C)
        start, end = cparse.find_table(text, "sDexSearchTypeIds[NUMBER_OF_MON_TYPES]")
        body = text[start:end]
        body = cparse.insert_before_close(body, len(body), f"    {const},")
        self.project.write(POKEDEX_C, text[:start] + body + text[end:])

        # union room trading board (before the Exit item)
        text = self.project.read(UNION_ROOM_H)
        start, end = cparse.find_table(text, "sTradingBoardTypes[NUMBER_OF_MON_TYPES]")
        body = text[start:end]
        exit_re = re.search(r"\n\s*\{\s*sText_Exit\s*,\s*NUMBER_OF_MON_TYPES\s*\}", body)
        if not exit_re:
            raise ProjectError("could not find trading board exit entry")
        body = body[:exit_re.start()] + f"\n    {{ gTypeNames[{const}], {const} }}," + body[exit_re.start():]
        self.project.write(UNION_ROOM_H, text[:start] + body + text[end:])

        return {"const": const,
                "message": f"Added type {const} = {new} (neutral matchups, template {template})",
                "files": [POKEMON_CONSTANTS_H, BATTLE_MAIN_C, BATTLE_MESSAGE_C,
                          SUMMARY_SCREEN_C, MENU_C, POKEDEX_C, UNION_ROOM_H]}

    def _template_type_value(self, rel: str, marker: str, template: str) -> str:
        v = self._entry_value(rel, marker, template)
        return v.strip() if v else "0"

    def _template_menu_icon(self, template: str) -> str:
        text = self.project.read(MENU_C)
        start, end = cparse.find_table(text, "sMenuInfoIcons[]")
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key == f"{template} + 1":
                return e.value.strip()
        return "{ 32, 12, 0x20 }"

    # =================================================================== move
    def _create_moves(self, p: dict) -> dict:
        suffix = p["suffix"]
        const = self._group_const("moves", suffix)
        self._check_new("moves", const)
        template = p.get("template") or "MOVE_POUND"
        if template not in self.constants.moves().names():
            raise ProjectError(f"unknown template move: {template}")
        name = self._display(p, suffix, 12)
        self._validate_move_payload(p)

        text = self.project.read(MOVES_CONSTANTS_H)
        m = re.search(r"^#define\s+MOVES_COUNT\s+(\d+)[ \t]*$", text, re.M)
        if not m:
            raise ProjectError("MOVES_COUNT not found")
        new = int(m.group(1))
        text = text[:m.start()] + f"#define MOVES_COUNT {new + 1}" + text[m.end():]
        last = list(re.finditer(r"^#define\s+MOVE_\w+\s+\d+[ \t]*$", text, re.M))[-1]
        text = (text[:last.end()] + f"\n#define {const} {new}" + text[last.end():])
        self.project.write(MOVES_CONSTANTS_H, text)
        files = [MOVES_CONSTANTS_H]

        # --- battle move data (all BattleMove fields)
        value = self._entry_value(MOVE_DATA_H, "gBattleMoves[MOVES_COUNT]", template)
        if value is None:
            raise ProjectError(f"template move missing from gBattleMoves: {template}")
        for fname in ("effect", "power", "type", "accuracy", "pp",
                      "secondaryEffectChance", "target", "priority", "flags"):
            fval = p.get(fname)
            if fval not in (None, ""):
                value = cparse.set_struct_field(value, fname, str(fval))
        self._append_table_entry(MOVE_DATA_H, "gBattleMoves[MOVES_COUNT]",
                                 f"    [{const}] = {value},")
        files.append(MOVE_DATA_H)

        # --- move name
        self._append_table_entry(
            MOVE_NAMES_H, "gMoveNames[MOVES_COUNT]",
            f'    [{const}] = _("{_cstr(name)}"),')
        files.append(MOVE_NAMES_H)

        # --- contest data
        cval = self._entry_value(CONTEST_MOVES_H, "gContestMoves[MOVES_COUNT]", template)
        if cval is not None:
            for src, dst in (("contest_effect", "effect"),
                             ("contest_category", "contestCategory")):
                v = p.get(src)
                if v in (None, ""):
                    continue
                try:
                    cval = cparse.set_struct_field(cval, dst, v)
                except KeyError:
                    cval = (f"{{ .effect = {p.get('contest_effect') or 'CONTEST_EFFECT_HIGHLY_APPEALING'}, "
                            f".contestCategory = {p.get('contest_category') or 'CONTEST_CATEGORY_COOL'}, "
                            ".comboStarterId = 0 }")
                    break
            self._append_table_entry(CONTEST_MOVES_H, "gContestMoves[MOVES_COUNT]",
                                     f"    [{const}] = {cval},")
            files.append(CONTEST_MOVES_H)

        # --- description text + pointer (indexed move - 1)
        desc = (p.get("description") or f"{name.title()}.").strip()
        desc_sym = f"s{camel(suffix)}Description"
        text = self.project.read(MOVE_DESCRIPTIONS_H)
        anchor = "const u8 *const gMoveDescriptionPointers"
        if anchor not in text:
            raise ProjectError("gMoveDescriptionPointers not found")
        wrapped = _wrap_text(desc, 34)
        text = text.replace(
            anchor,
            f'static const u8 {desc_sym}[] = _(\n    "{_cstr(wrapped)}");\n\n' + anchor, 1)
        self.project.write(MOVE_DESCRIPTIONS_H, text)
        self._append_table_entry(
            MOVE_DESCRIPTIONS_H, "gMoveDescriptionPointers",
            f"    [{const} - 1] = {desc_sym},")
        files.append(MOVE_DESCRIPTIONS_H)

        # --- battle animation (positional table in assembly)
        text = self.project.read(BATTLE_ANIM_SCRIPTS_S)
        marker = "gBattleAnims_Moves::"
        pos = text.find(marker)
        if pos == -1:
            raise ProjectError("gBattleAnims_Moves not found")
        sentinel_m = re.search(r"^\t\.4byte Move_COUNT\b.*$", text[pos:], re.M)
        if not sentinel_m:
            raise ProjectError("end of move animation table not found")
        line_start = pos + sentinel_m.start()
        text = text[:line_start] + f"\t.4byte Move_{template[5:]}\n" + text[line_start:]
        self.project.write(BATTLE_ANIM_SCRIPTS_S, text)
        files.append(BATTLE_ANIM_SCRIPTS_S)

        notes = []
        if p.get("add_tm"):
            notes += self._create_tm_for_move(const, name, p.get("type") or "TYPE_NORMAL")
            files += [TMHM_CONSTANTS_H, ITEMS_CONSTANTS_H, ITEM_DATA_H, ITEM_ICON_H,
                      ITEM_EFFECTS_H]
        if p.get("add_tutor"):
            notes += self._add_tutor_move(const)
            files += [TUTOR_CONSTANTS_H, TUTOR_LEARNSETS_H]

        message = f"Added move {const} = {new} (cloned from {template})"
        if notes:
            message += " · " + "; ".join(notes)
        return {"const": const, "message": message, "files": files}

    def _validate_move_payload(self, p: dict) -> None:
        for field, group in (
            ("effect", "move_effects"), ("type", "types"), ("target", "move_targets"),
            ("contest_effect", "contest_effects"),
            ("contest_category", "contest_categories"),
        ):
            v = p.get(field)
            if v not in (None, "") and v not in getattr(self.constants, group)().names():
                raise ProjectError(f"unknown {field}: {v}")
        for field in ("power", "accuracy", "pp", "secondaryEffectChance"):
            v = p.get(field)
            if v in (None, ""):
                continue
            try:
                iv = int(v)
            except (TypeError, ValueError):
                raise ProjectError(f"{field} must be an integer")
            if not 0 <= iv <= 255:
                raise ProjectError(f"{field} must be 0..255")
        v = p.get("priority")
        if v not in (None, ""):
            try:
                iv = int(v)
            except (TypeError, ValueError):
                raise ProjectError("priority must be an integer")
            if not -128 <= iv <= 127:
                raise ProjectError("priority must be -128..127")
        flags = (p.get("flags") or "").strip()
        if flags and flags != "0":
            for tok in flags.split("|"):
                tok = tok.strip()
                if tok and tok not in self.constants.move_flags().names():
                    raise ProjectError(f"unknown move flag: {tok}")

    def _create_tm_for_move(self, move_const: str, move_name: str,
                            move_type: str) -> list[str]:
        suffix = move_const[len("MOVE_"):]
        notes = []
        # 1. add to FOREACH_TM (this also creates the TMHM learnset field and
        #    the ITEM_TM_<MOVE> alias).
        text = self.project.read(TMHM_CONSTANTS_H)
        if re.search(rf"\bF\({re.escape(suffix)}\)", text):
            return [f"{move_const} is already a TM/HM"]
        tm_start = text.find("#define FOREACH_TM(F)")
        hm_start = text.find("#define FOREACH_HM(F)", tm_start)
        if tm_start == -1 or hm_start == -1:
            raise ProjectError("FOREACH_TM/FOREACH_HM not found")
        block = text[tm_start:hm_start]
        lines = list(re.finditer(r"^([ \t]*)F\((\w+)\)[ \t]*(\\?)[ \t]*$", block, re.M))
        if not lines:
            raise ProjectError("FOREACH_TM has no entries")
        last = lines[-1]
        insert_at = tm_start + last.end(0)
        text = text[:insert_at] + f" \\\n{last.group(1)}F({suffix})" + text[insert_at:]
        self.project.write(TMHM_CONSTANTS_H, text)
        notes.append(f"{suffix} added to FOREACH_TM")

        # 2. add the TM item constant right after the last TM item
        text = self.project.read(ITEMS_CONSTANTS_H)
        nums = [int(x) for x in re.findall(r"\bITEM_TM(\d+)\b", text)]
        num = max(nums) + 1
        last = list(re.finditer(r"^(\s*)ITEM_TM\d+,[ \t]*$", text, re.M))[-1]
        text = text[:last.end()] + f"\n{last.group(1)}ITEM_TM{num:02d}," + text[last.end():]
        text = re.sub(r"^(#define\s+NUM_TECHNICAL_MACHINES)\s+\d+", rf"\g<1> {num}",
                      text, flags=re.M)
        self.project.write(ITEMS_CONSTANTS_H, text)
        notes.append(f"ITEM_TM{num:02d} created")

        # 3. gItems entry + description
        gfx = self.project.read(GRAPHICS_H)
        pal = f"gItemIconPalette_{camel(move_type[5:])}TMHM"
        if pal not in gfx:
            pal = "gItemIconPalette_NormalTMHM"
        desc_sym = f"sTM{num:02d}Desc"
        text = self.project.read(ITEM_DATA_H)
        desc_line = (f'static const u8 {desc_sym}[] = '
                     f'_("Teaches {_cstr(move_name)} to a POKéMON.");\n\n')
        text = text.replace("const struct Item gItems[]", desc_line + "const struct Item gItems[]", 1)
        anchor = "    [ITEM_HM_CUT] ="
        if anchor not in text:
            raise ProjectError("ITEM_HM_CUT entry not found")
        entry = (f"    [ITEM_TM_{suffix}] =\n"
                 f"    {{\n"
                 f'        .name = _("TM{num:02d}"),\n'
                 f"        .itemId = ITEM_TM{num:02d},\n"
                 f"        .price = 3000,\n"
                 f"        .description = {desc_sym},\n"
                 f"        .pocket = POCKET_TM_HM,\n"
                 f"        .type = ITEM_USE_PARTY_MENU,\n"
                 f"        .fieldUseFunc = ItemUseOutOfBattle_TMHM,\n"
                 f"    }},\n\n")
        text = text.replace(anchor, entry + anchor, 1)
        self.project.write(ITEM_DATA_H, text)

        # 4. icon
        self._append_table_entry(
            ITEM_ICON_H, "gItemIconTable[ITEMS_COUNT + 1][2]",
            f"    [ITEM_TM{num:02d}] = {{gItemIcon_TM, {pal}}},")

        # 5. keep the held-item effect table index in range
        text = self.project.read(ITEM_EFFECTS_H)
        start, end = cparse.find_table(text, "gItemEffectTable[]")
        body = text[start:end]
        want = f"[ITEM_TM{num:02d} - ITEM_POTION]"
        if not re.search(re.escape(want), body):
            body = cparse.insert_before_close(body, len(body), f"    {want} = NULL,")
        self.project.write(ITEM_EFFECTS_H, text[:start] + body + text[end:])
        return notes

    def _add_tutor_move(self, move_const: str) -> list[str]:
        text = self.project.read(TUTOR_LEARNSETS_H)
        if re.search(rf"=\s*{re.escape(move_const)}\s*,", text):
            return [f"{move_const} is already in the tutor list"]
        ctext = self.project.read(TUTOR_CONSTANTS_H)
        m = re.search(r"^#define\s+TUTOR_MOVE_COUNT\s+(\d+)", ctext, re.M)
        if not m:
            raise ProjectError("TUTOR_MOVE_COUNT not found")
        count = int(m.group(1))
        if count >= 32:
            raise ProjectError("the tutor bitfield is full (32 moves)")
        suffix = move_const[len("MOVE_"):]
        last = list(re.finditer(r"^#define\s+TUTOR_MOVE_(?!COUNT)\w+\s+\d+[ \t]*$",
                                ctext, re.M))[-1]
        ctext = ctext[:last.end()] + f"\n#define TUTOR_MOVE_{suffix} {count}" + ctext[last.end():]
        ctext = re.sub(r"^(#define\s+TUTOR_MOVE_COUNT)(\s+)\d+",
                       rf"\g<1>\g<2>{count + 1}", ctext, flags=re.M)
        self.project.write(TUTOR_CONSTANTS_H, ctext)
        self._append_table_entry(
            TUTOR_LEARNSETS_H, "gTutorMoves[TUTOR_MOVE_COUNT]",
            f"    [TUTOR_MOVE_{suffix}] = {move_const},")
        return [f"{move_const} added to the tutor list"]

    # =================================================================== item
    def _create_items(self, p: dict) -> dict:
        suffix = p["suffix"]
        const = self._group_const("items", suffix)
        self._check_new("items", const)
        name = self._display(p, suffix, 12)
        template = p.get("template") or "ITEM_NONE"
        if template not in self.constants.items().names():
            raise ProjectError(f"unknown template item: {template}")
        detail = get_item_detail(self.project, self.constants, template)
        tpl_pocket = detail["fields"].get("pocket", "")
        if tpl_pocket in ("POCKET_BERRIES", "POCKET_POKE_BALLS", "POCKET_TM_HM"):
            raise ProjectError(
                f"template {template} is a berry/ball/TM; choose a regular item")
        pocket = p.get("pocket") or "POCKET_ITEMS"
        if pocket not in self.constants.item_pockets().names():
            raise ProjectError(f"unknown bag pocket: {pocket}")
        if pocket in ("POCKET_BERRIES", "POCKET_POKE_BALLS", "POCKET_TM_HM"):
            raise ProjectError(f"{pocket} items need their dedicated creator (berry/ball/TM)")
        itype = p.get("type") or "ITEM_USE_BAG_MENU"
        if itype not in self.constants.item_use_types().names():
            raise ProjectError(f"unknown item use type: {itype}")
        desc = (p.get("description") or "").strip()
        self._validate_ints(p, {"price": (0, 65535), "holdEffectParam": (0, 255),
                                "battleUsage": (0, 255), "secondaryId": (0, 255)})

        # enum: insert before ITEMS_COUNT
        text = self.project.read(ITEMS_CONSTANTS_H)
        m = re.search(r"^(\s*)ITEMS_COUNT\s*$", text, re.M)
        if not m:
            raise ProjectError("ITEMS_COUNT not found")
        text = text[:m.start()] + f"{m.group(1)}{const},\n" + text[m.start():]
        self.project.write(ITEMS_CONSTANTS_H, text)

        camel_name = camel(suffix)
        desc_sym = f"s{camel_name}Desc"
        text = self.project.read(ITEM_DATA_H)
        anchor = "const struct Item gItems[]"
        desc_line = f'static const u8 {desc_sym}[] = _("{_cstr(desc)}");\n\n'
        text = text.replace(anchor, desc_line + anchor, 1)
        value = self._entry_value(ITEM_DATA_H, "gItems[]", template) or "{}"
        overrides = {
            "name": f'_("{_cstr(name)}")',
            "itemId": const,
            "description": desc_sym,
            "pocket": pocket,
            "type": itype,
        }
        for fname in ("price", "holdEffect", "holdEffectParam", "battleUsage",
                      "secondaryId", "fieldUseFunc", "battleUseFunc"):
            v = p.get(fname)
            if v not in (None, ""):
                overrides[fname] = str(v)
        if p.get("importance"):
            overrides["importance"] = "1"
        else:
            overrides["importance"] = "0"
        value = self._apply_struct_fields(value, overrides)
        start, end = cparse.find_table(text, "gItems[]")
        body = cparse.insert_before_close(text[start:end], end - start,
                                          f"    [{const}] = {value},")
        text = text[:start] + body + text[end:]
        self.project.write(ITEM_DATA_H, text)

        # icon: clone the template's icon
        icon, palette = detail["icon"]
        self._append_table_entry(
            ITEM_ICON_H, "gItemIconTable[ITEMS_COUNT + 1][2]",
            f"    [{const}] = {{{icon}, {palette}}},")

        # held-item effect: clone the template's effect
        text = self.project.read(ITEM_EFFECTS_H)
        start, end = cparse.find_table(text, "gItemEffectTable[]")
        body = text[start:end]
        want = f"[{const} - ITEM_POTION]"
        if not re.search(re.escape(want), body):
            body = cparse.insert_before_close(
                body, len(body), f"    {want} = {detail['effect']},")
        self.project.write(ITEM_EFFECTS_H, text[:start] + body + text[end:])

        return {"const": const,
                "message": f"Added item {const} (cloned from {template})",
                "files": [ITEMS_CONSTANTS_H, ITEM_DATA_H, ITEM_ICON_H, ITEM_EFFECTS_H]}

    def _apply_struct_fields(self, value: str, fields: dict[str, str]) -> str:
        for k, v in fields.items():
            try:
                value = cparse.set_struct_field(value, k, v)
            except KeyError:
                end = cparse.find_matching(value, 0)
                if end == -1:
                    raise ProjectError("malformed struct initializer")
                value = value[:end] + f"\n        .{k} = {v}," + value[end:]
        return value

    def _validate_ints(self, p: dict, fields: dict[str, tuple[int, int]]) -> None:
        for name, (lo, hi) in fields.items():
            v = p.get(name)
            if v in (None, ""):
                continue
            try:
                iv = int(v)
            except (TypeError, ValueError):
                raise ProjectError(f"{name} must be an integer")
            if not lo <= iv <= hi:
                raise ProjectError(f"{name} must be {lo}..{hi}")

    # =========================================================== national dex
    def _create_national_dex(self, p: dict) -> dict:
        suffix = p["suffix"]
        const = self._group_const("national_dex", suffix)
        self._check_new("national_dex", const)
        text = self.project.read(POKEDEX_CONSTANTS_H)
        count_m = re.search(r"^#define\s+NATIONAL_DEX_COUNT\s+(\w+)", text, re.M)
        if not count_m:
            raise ProjectError("NATIONAL_DEX_COUNT not found")
        anchor = count_m.group(1)
        anchor_re = re.compile(rf"^(\s*){re.escape(anchor)},\s*$", re.M)
        m = anchor_re.search(text)
        if not m:
            raise ProjectError(f"{anchor} not found in the National Dex enum")
        text = text[:m.end()] + f"\n{m.group(1)}{const}," + text[m.end():]
        text = re.sub(r"^(#define\s+NATIONAL_DEX_COUNT)\s+\w+",
                      rf"\1 {const}", text, flags=re.M)
        self.project.write(POKEDEX_CONSTANTS_H, text)

        camel_name = camel(suffix)
        desc_sym = f"g{camel_name}PokedexText"
        desc = (p.get("description") or "").strip()
        text = self.project.read(POKEDEX_TEXT_H)
        if not text.endswith("\n"):
            text += "\n"
        text += (f"\nconst u8 {desc_sym}[] = _(\n"
                 f'    "{_cstr(desc)}");\n')
        self.project.write(POKEDEX_TEXT_H, text)

        category = (p.get("category") or "CUSTOM").strip()
        height = int(p.get("height") or 10)
        weight = int(p.get("weight") or 100)
        entry = (f"    [{const}] =\n"
                 f"    {{\n"
                 f'        .categoryName = _("{_cstr(category)}"),\n'
                 f"        .height = {height},\n"
                 f"        .weight = {weight},\n"
                 f"        .description = {desc_sym},\n"
                 f"        .pokemonScale = 256,\n"
                 f"        .pokemonOffset = 0,\n"
                 f"        .trainerScale = 256,\n"
                 f"        .trainerOffset = 0,\n"
                 f"    }},")
        self._append_table_entry(POKEDEX_ENTRIES_H, "gPokedexEntries[]", entry)

        files = [POKEDEX_CONSTANTS_H, POKEDEX_TEXT_H, POKEDEX_ENTRIES_H]
        for marker in ("gPokedexOrder_Alphabetical[]", "gPokedexOrder_Weight[]",
                       "gPokedexOrder_Height[]"):
            self._append_table_entry(POKEDEX_ORDERS_H, marker, f"    {const},")
        files.append(POKEDEX_ORDERS_H)

        species = p.get("context_species")
        if species:
            self._assign_dex(species, const)
            files.append(POKEMON_C)
        return {"const": const, "message": f"Added National Dex entry {const}",
                "files": files}

    def _assign_dex(self, species: str, const: str) -> None:
        self.species._write_dex_mapping(species, const, None)  # noqa: SLF001

    # =============================================================== hoenn dex
    def _create_hoenn_dex(self, p: dict) -> dict:
        suffix = p["suffix"]
        const = self._group_const("hoenn_dex", suffix)
        self._check_new("hoenn_dex", const)
        target = p.get("national_target") or "NATIONAL_DEX_BULBASAUR"
        if target not in self.constants.national_dex().names():
            raise ProjectError(f"unknown National Dex constant: {target}")
        text = self.project.read(POKEDEX_CONSTANTS_H)
        count_m = re.search(r"^#define\s+HOENN_DEX_COUNT\s+(\w+)", text, re.M)
        if not count_m:
            raise ProjectError("HOENN_DEX_COUNT not found")
        anchor = count_m.group(1)
        anchor_re = re.compile(rf"^(\s*){re.escape(anchor)},\s*$", re.M)
        m = anchor_re.search(text)
        if not m:
            raise ProjectError(f"{anchor} not found in the Hoenn Dex enum")
        text = text[:m.end()] + f"\n{m.group(1)}{const}," + text[m.end():]
        text = re.sub(r"^(#define\s+HOENN_DEX_COUNT)\s+\w+",
                      rf"\1 {const}", text, flags=re.M)
        self.project.write(POKEDEX_CONSTANTS_H, text)

        text = self.project.read(POKEMON_C)
        # Adding a Hoenn entry shifts the "excluded" alias entries after
        # HOENN_DEX_DEOXYS, so the reverse-order table must cover them all.
        text = text.replace(
            "static const u16 sHoennToNationalOrder[NUM_SPECIES - 1]",
            "static const u16 sHoennToNationalOrder[HOENN_DEX_OLD_UNOWN_Z]")
        start, end = cparse.find_table(text, "sHoennToNationalOrder")
        body = text[start:end]
        body = cparse.insert_before_close(
            body, len(body), f"    [{const} - 1] = {target},")
        self.project.write(POKEMON_C, text[:start] + body + text[end:])

        files = [POKEDEX_CONSTANTS_H, POKEMON_C]
        species = p.get("context_species")
        if species:
            self.species._write_dex_mapping(species, None, const)  # noqa: SLF001
        return {"const": const, "message": f"Added Hoenn Dex entry {const}",
                "files": files}


def _cstr(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _wrap_text(text: str, width: int) -> str:
    words = text.split()
    lines, cur = [], ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= width:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return "\n".join(lines)
