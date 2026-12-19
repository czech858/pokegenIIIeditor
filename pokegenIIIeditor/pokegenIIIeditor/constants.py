"""Parse the project's constant headers for dropdowns and validation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .cparse import find_matching, split_top_level, strip_comments
from .project import Project

_DEFINE_RE = re.compile(r"^\s*#define\s+([A-Za-z_]\w*)\s*(.*)$")


@dataclass
class ConstGroup:
    id: str
    label: str
    items: list[dict] = field(default_factory=list)

    def names(self) -> set[str]:
        return {i["name"] for i in self.items}

    def to_json(self) -> dict:
        return {"id": self.id, "label": self.label, "items": self.items}


def parse_defines(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = _DEFINE_RE.match(line)
        if not m:
            continue
        name, value = m.group(1), m.group(2).strip()
        if not value:
            continue
        # Drop trailing comments outside of strings.
        value = _strip_line_comment(value)
        out[name] = value
    return out


def _strip_line_comment(value: str) -> str:
    in_str = False
    esc = False
    for i, c in enumerate(value):
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "/" and value[i:i + 2] == "//":
                return value[:i].rstrip()
    return value


def parse_enums(text: str) -> dict[str, int]:
    """Parse simple ``enum { A, B = 3, ... };`` blocks (values may be exprs)."""
    out: dict[str, int] = {}
    for m in re.finditer(r"\benum\b[^;{]*\{", text):
        brace = m.end() - 1
        end = find_matching(text, brace)
        if end == -1:
            continue
        body = strip_comments(text[brace + 1:end])
        # Drop preprocessor conditionals so guarded enum members are counted.
        body = re.sub(r"(?m)^[ \t]*#.*$", "", body)
        next_val = 0
        unresolved = False
        for part in split_top_level(body):
            part = part.strip()
            if not part:
                continue
            if "=" in part:
                name, expr = part.split("=", 1)
                name = name.strip()
                expr = expr.strip()
                try:
                    next_val = int(expr, 0)
                    unresolved = False
                except ValueError:
                    # Expression: try to resolve against already known names.
                    resolved = _eval_expr(expr, out)
                    if resolved is None:
                        out[name] = None  # type: ignore[assignment]
                        unresolved = True
                        continue
                    next_val = resolved
                    unresolved = False
            else:
                name = part
            if unresolved:
                out[name] = None  # type: ignore[assignment]
                continue
            out[name] = next_val
            next_val += 1
    return out


def _eval_expr(expr: str, table: dict[str, int]) -> Optional[int]:
    def repl(m: re.Match) -> str:
        name = m.group(0)
        if name in table and table[name] is not None:
            return str(table[name])
        raise KeyError(name)

    try:
        py = re.sub(r"\b[A-Za-z_]\w*\b", repl, expr)
        return int(eval(py, {"__builtins__": {}}, {}))  # noqa: S307 - digits/operators only
    except Exception:
        return None


def resolve_constants(raw: dict[str, str]) -> dict[str, Optional[int]]:
    cache: dict[str, Optional[int]] = {}

    def resolve(name: str, depth: int = 0) -> Optional[int]:
        if name in cache:
            return cache[name]
        if depth > 20 or name not in raw:
            return None
        expr = raw[name]

        def repl(m: re.Match) -> str:
            other = m.group(0)
            if other.isdigit():
                return other
            val = resolve(other, depth + 1)
            if val is None:
                raise KeyError(other)
            return str(val)

        try:
            py = re.sub(r"\b[A-Za-z_]\w*\b", repl, expr)
            val = int(eval(py, {"__builtins__": {}}, {}))  # noqa: S307
        except Exception:
            val = None
        cache[name] = val
        return val

    for name in raw:
        resolve(name)
    return cache


class Constants:
    """All constant groups the editor offers in dropdowns."""

    def __init__(self, project: Project):
        self.project = project
        self._cache: dict[str, ConstGroup] = {}
        self._raw: dict[str, dict[str, str]] = {}
        self._values: dict[str, dict[str, Optional[int]]] = {}
        self._numeric_table: Optional[dict[str, Optional[int]]] = None
        self.species_raw = self._load_raw("include/constants/species.h")
        self.species_values = self._load_values("include/constants/species.h")

    # ------------------------------------------------------------------ load
    def _load_raw(self, rel: str) -> dict[str, str]:
        if rel not in self._raw:
            text = self.project.read(rel)
            raw = parse_defines(text)
            for name, value in parse_enums(text).items():
                raw.setdefault(name, str(value) if value is not None else "0")
            self._raw[rel] = raw
        return self._raw[rel]

    def _load_values(self, rel: str) -> dict[str, Optional[int]]:
        if rel not in self._values:
            self._values[rel] = resolve_constants(self._load_raw(rel))
        return self._values[rel]

    def _group(self, gid: str, label: str, rel: str, prefix: str) -> ConstGroup:
        if gid in self._cache:
            return self._cache[gid]
        try:
            raw = self._load_raw(rel)
            values = self._load_values(rel)
        except Exception:
            # Optional group file missing/unsupported in this checkout.
            grp = ConstGroup(gid, label, [])
            self._cache[gid] = grp
            return grp
        items = []
        for name, expr in raw.items():
            if not name.startswith(prefix):
                continue
            val = values.get(name)
            items.append({"name": name, "value": val, "expr": expr})
        items.sort(key=lambda i: (i["value"] is None, i["value"] if i["value"] is not None else 0, i["name"]))
        grp = ConstGroup(gid, label, items)
        self._cache[gid] = grp
        return grp

    # --------------------------------------------------------------- groups
    def species(self) -> ConstGroup:
        if "species" in self._cache:
            return self._cache["species"]
        items = []
        for name, expr in self.species_raw.items():
            if not name.startswith("SPECIES_"):
                continue
            val = self.species_values.get(name)
            items.append({"name": name, "value": val, "expr": expr})
        items.sort(key=lambda i: (i["value"] is None, i["value"] if i["value"] is not None else 0, i["name"]))
        grp = ConstGroup("species", "Species", items)
        self._cache["species"] = grp
        return grp

    def types(self) -> ConstGroup:
        return self._group("types", "Types", "include/constants/pokemon.h", "TYPE_")

    def abilities(self) -> ConstGroup:
        return self._group("abilities", "Abilities", "include/constants/abilities.h", "ABILITY_")

    def items(self) -> ConstGroup:
        return self._group("items", "Items", "include/constants/items.h", "ITEM_")

    def moves(self) -> ConstGroup:
        return self._group("moves", "Moves", "include/constants/moves.h", "MOVE_")

    def growth_rates(self) -> ConstGroup:
        return self._group("growth_rates", "Growth rates", "include/constants/pokemon.h", "GROWTH_")

    def egg_groups(self) -> ConstGroup:
        return self._group("egg_groups", "Egg groups", "include/constants/pokemon.h", "EGG_GROUP_")

    def body_colors(self) -> ConstGroup:
        return self._group("body_colors", "Body colors", "include/constants/pokemon.h", "BODY_COLOR_")

    def item_pockets(self) -> ConstGroup:
        return self._group("item_pockets", "Bag pockets", "include/constants/item.h", "POCKET_")

    def item_use_types(self) -> ConstGroup:
        return self._group("item_use_types", "Item use types",
                           "include/constants/items.h", "ITEM_USE_")

    def move_effects(self) -> ConstGroup:
        return self._group("move_effects", "Move effects",
                           "include/constants/battle_move_effects.h", "EFFECT_")

    def move_targets(self) -> ConstGroup:
        if self.project.profile == "expansion":
            return self._group("move_targets", "Move targets",
                               "include/constants/battle.h", "TARGET_")
        return self._group("move_targets", "Move targets", "include/battle.h", "MOVE_TARGET_")

    def move_flags(self) -> ConstGroup:
        return self._group("move_flags", "Move flags",
                           "include/constants/pokemon.h", "FLAG_")

    def contest_effects(self) -> ConstGroup:
        return self._group("contest_effects", "Contest effects",
                           "include/constants/contest.h", "CONTEST_EFFECT_")

    def contest_categories(self) -> ConstGroup:
        return self._group("contest_categories", "Contest categories",
                           "include/constants/global.h", "CONTEST_CATEGORY_")

    def trainer_classes(self) -> ConstGroup:
        return self._group("trainer_classes", "Trainer classes", "include/constants/trainers.h", "TRAINER_CLASS_")

    def trainer_pics(self) -> ConstGroup:
        return self._group("trainer_pics", "Trainer pics", "include/constants/trainers.h", "TRAINER_PIC_")

    def encounter_music(self) -> ConstGroup:
        return self._group("encounter_music", "Encounter music", "include/constants/trainers.h", "TRAINER_ENCOUNTER_MUSIC_")

    def ai_flags(self) -> ConstGroup:
        if self.project.profile == "expansion":
            return self._group("ai_flags", "AI flags",
                               "include/constants/battle_ai.h", "AI_FLAG_")
        return self._group("ai_flags", "AI flags", "include/constants/battle_ai.h", "AI_SCRIPT_")

    def national_dex(self) -> ConstGroup:
        return self._group("national_dex", "National Dex", "include/constants/pokedex.h", "NATIONAL_DEX_")

    def hoenn_dex(self) -> ConstGroup:
        return self._group("hoenn_dex", "Hoenn Dex", "include/constants/pokedex.h", "HOENN_DEX_")

    def all_groups(self) -> list[ConstGroup]:
        return [
            self.species(), self.types(), self.abilities(), self.items(),
            self.moves(), self.growth_rates(), self.egg_groups(),
            self.body_colors(), self.trainer_classes(), self.trainer_pics(),
            self.encounter_music(), self.ai_flags(), self.national_dex(),
            self.hoenn_dex(), self.item_pockets(), self.move_effects(),
            self.move_targets(), self.move_flags(), self.contest_effects(),
            self.contest_categories(), self.item_use_types(),
        ]

    # --------------------------------------------------------------- helpers
    def species_by_name(self) -> dict[str, dict]:
        return {i["name"]: i for i in self.species().items}

    def real_species(self) -> list[dict]:
        """Species below SPECIES_EGG, sorted by ID (Unown forms excluded)."""
        egg = self.species_values.get("SPECIES_EGG")
        out = [i for i in self.species().items
               if i["value"] is not None and i["value"] < (egg or 0)
               and i["name"] not in ("SPECIES_NONE",)]
        return out

    def resolve_numeric(self, expr: str) -> Optional[int]:
        """Resolve a constant/macro expression to an integer when possible."""
        expr = (expr or "").strip()
        if not expr:
            return None
        try:
            return int(expr, 0)
        except ValueError:
            pass
        table: dict[str, Optional[int]] = {}
        if self._numeric_table is None:
            for rel in (
                "include/constants/pokemon.h", "include/constants/species.h",
                "include/constants/items.h", "include/constants/moves.h",
                "include/constants/abilities.h", "include/constants/battle.h",
                "include/constants/pokedex.h", "include/constants/trainers.h",
            ):
                try:
                    table.update(self._load_values(rel))
                except Exception:
                    continue
            self._numeric_table = table
        table = self._numeric_table
        if expr in table:
            return table[expr]
        try:
            py = re.sub(
                r"\b[A-Za-z_]\w*\b",
                lambda m: str(table[m.group(0)]) if table.get(m.group(0)) is not None
                else (_ for _ in ()).throw(KeyError(m.group(0))),
                expr)
            return int(eval(py, {"__builtins__": {}}, {}))  # noqa: S307
        except Exception:
            return None

    def validate_constant(self, group: ConstGroup, value: str) -> bool:
        return value in group.names()
