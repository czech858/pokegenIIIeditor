"""Moves, items, move pools and evolutions for pokeemerald-expansion."""

from __future__ import annotations

import json
import re
from typing import Optional

from . import cparse
from .constants import Constants
from .moves import (
    MAX_LEVEL_UP_MOVES, EvolutionModel, MovePoolModel,
)
from .project import Project, ProjectError
from .species import SpeciesModel, camel

MOVES_INFO_H = "src/data/moves_info.h"
ITEMS_INFO_H = "src/data/items.h"
LEVEL_UP_DIR = "src/data/pokemon/level_up_learnsets"
EGG_MOVES_H = "src/data/pokemon/egg_moves.h"
ALL_LEARNABLES_JSON = "src/data/pokemon/all_learnables.json"
TMHM_CONSTANTS_H = "include/constants/tms_hms.h"


def _entry_value(project: Project, rel: str, marker: str, key: str) -> Optional[str]:
    text = project.read(rel)
    start, end = cparse.find_table(text, marker)
    for e in cparse.iter_designated_entries(text[start:end]):
        if e.key == key:
            return e.value
    return None


def _text_of(value: str) -> str:
    m = re.search(r'COMPOUND_STRING\(\s*((?:"(?:[^"\\]|\\.)*"\s*)+)\)', value or "", re.S)
    if not m:
        m = re.search(r'\(\s*((?:"(?:[^"\\]|\\.)*"\s*)+)\)', value or "", re.S)
    if not m:
        return ""
    return "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)))


def get_move_detail(project: Project, constants: Constants, const: str) -> dict:
    if const not in constants.moves().names():
        raise ProjectError(f"unknown move: {const}")
    value = _entry_value(project, MOVES_INFO_H, "gMovesInfo[MOVES_COUNT_ALL]", const) or "{}"
    fields = cparse.parse_struct_fields(value)
    name = _text_of(fields.get("name", "")) or const.replace("MOVE_", "").title()
    return {
        "const": const,
        "name": name,
        "battle": fields,
        "contest": {
            "effect": fields.get("contestEffect", ""),
            "contestCategory": fields.get("contestCategory", ""),
        },
        "description_symbol": fields.get("description", ""),
        "description_text": _text_of(fields.get("description", "")),
    }


def get_item_detail(project: Project, constants: Constants, const: str) -> dict:
    if const not in constants.items().names():
        raise ProjectError(f"unknown item: {const}")
    value = _entry_value(project, ITEMS_INFO_H, "gItemsInfo[]", const) or "{}"
    fields = cparse.parse_struct_fields(value)
    name = _text_of(fields.get("name", "")) or const.replace("ITEM_", "").title()
    icon = [fields.get("iconPic", "gItemIcon_QuestionMark"),
            fields.get("iconPalette", "gItemIconPalette_QuestionMark")]
    return {
        "const": const,
        "name": name,
        "fields": fields,
        "icon": icon,
        "effect": fields.get("effect", "NULL"),
        "description_text": _text_of(fields.get("description", "")),
    }


class ExpansionMovePoolModel(MovePoolModel):
    def _parse_tmhm_list(self) -> list[str]:
        return sorted(self._tmhm_names())

    def _parse_tutor_list(self) -> list[dict]:
        data, _text = self._learnables()
        tm = self._tmhm_names()
        seen: dict[str, None] = {}
        for moves in data.values():
            for mv in moves:
                if mv not in tm:
                    seen.setdefault(mv, None)
        return [{"key": str(i), "move": mv} for i, mv in enumerate(sorted(seen))]

    def _level_up_files(self) -> list[str]:
        return [str(p.relative_to(self.project.root))
                for p in sorted(self.project.root.glob(LEVEL_UP_DIR + "/*.h"))]

    def _find_array(self, symbol: str) -> tuple[str, str, int, int]:
        for rel in self._level_up_files():
            text = self.project.read(rel)
            m = re.search(rf"\b{re.escape(symbol)}\s*\[\]\s*=\s*\{{", text)
            if m:
                brace = m.end() - 1
                end = cparse.find_matching(text, brace)
                if end == -1:
                    raise ProjectError(f"unbalanced learnset array: {symbol}")
                return rel, text, brace + 1, end
        raise ProjectError(f"learnset array not found: {symbol}")

    def _pointer_symbol(self, species: str) -> Optional[str]:
        fields = self.species._fields(species)  # noqa: SLF001 - same feature
        return fields.get("levelUpLearnset")

    def _shared_count(self, symbol: str) -> int:
        if not hasattr(self, "_learnset_counts"):
            counts: dict[str, int] = {}
            for value in self.species.info_entries.values():
                m = re.search(r"\.levelUpLearnset\s*=\s*(\w+)", value)
                if m:
                    counts[m.group(1)] = counts.get(m.group(1), 0) + 1
            self._learnset_counts = counts
        return self._learnset_counts.get(symbol, 0)

    def get_level_up(self, species: str) -> dict:
        symbol = self._pointer_symbol(species)
        rows = []
        if symbol:
            _rel, text, body_start, body_end = self._find_array(symbol)
            for part in cparse.split_top_level(text[body_start:body_end]):
                m = re.match(r"LEVEL_UP_MOVE\(\s*(\d+)\s*,\s*(MOVE_\w+)\s*\)", part.strip())
                if m:
                    rows.append({"level": int(m.group(1)), "move": m.group(2)})
        return {"symbol": symbol, "rows": rows,
                "shared_by": self._shared_count(symbol) if symbol else 0}

    def set_level_up(self, species: str, rows: list[dict]) -> dict:
        self._require(species)
        if len(rows) > MAX_LEVEL_UP_MOVES:
            raise ProjectError(f"at most {MAX_LEVEL_UP_MOVES} level-up moves")
        clean = []
        for r in rows:
            lvl = int(r.get("level", 0))
            mv = r.get("move")
            if not 1 <= lvl <= 100:
                raise ProjectError("level must be 1..100")
            if mv not in self.all_moves:
                raise ProjectError(f"unknown move: {mv}")
            clean.append({"level": lvl, "move": mv})
        clean.sort(key=lambda r: (r["level"], r["move"]))
        symbol = self._pointer_symbol(species)
        if not symbol:
            raise ProjectError("species has no level-up learnset")
        rel, text, body_start, body_end = self._find_array(symbol)
        with self.project.backup_session(f"edit level-up moves {species}"):
            if self._shared_count(symbol) > 1:
                new_symbol = self._fork_symbol(symbol)
                semi = text.find(";", body_end)
                if semi == -1:
                    raise ProjectError("malformed learnset array (no semicolon)")
                new_array = ("\nstatic const struct LevelUpMove " + new_symbol + "[] = {\n"
                             + "".join(f"    LEVEL_UP_MOVE({r['level']:2d}, {r['move']}),\n"
                                       for r in clean)
                             + "    LEVEL_UP_END\n};\n")
                text = text[:semi + 1] + new_array + text[semi + 1:]
                self.project.write(rel, text)
                symbol = new_symbol
                self.species._mutate_entry(  # noqa: SLF001
                    species, lambda v: cparse.set_or_insert_struct_field(
                        v, "levelUpLearnset", symbol))
            else:
                new_body = ("\n" + "".join(
                    f"    LEVEL_UP_MOVE({r['level']:2d}, {r['move']}),\n" for r in clean)
                    + "    LEVEL_UP_END\n")
                text = text[:body_start] + new_body + text[body_end:]
                self.project.write(rel, text)
        self.species.reload()
        return self.get_level_up(species)

    def _fork_symbol(self, base: str) -> str:
        existing = set()
        for rel in self._level_up_files():
            existing |= set(re.findall(r"\b(s\w+LevelUpLearnset)\b",
                                       self.project.read(rel)))
        stem = base.replace("LevelUpLearnset", "")
        n = 1
        while f"{stem}Custom{n}LevelUpLearnset" in existing:
            n += 1
        return f"{stem}Custom{n}LevelUpLearnset"

    # ---------------------------------------------------------- learnables
    def _learnables(self) -> tuple[dict, str]:
        text = self.project.read(ALL_LEARNABLES_JSON)
        return json.loads(text), text

    def _learnable_key(self, species: str) -> str:
        return species[len("SPECIES_"):]

    def _tmhm_names(self) -> set[str]:
        text = self.project.read(TMHM_CONSTANTS_H)
        return {"MOVE_" + m.group(1) for m in re.finditer(r"\bF\((\w+)\)", text)}

    def get_tmhm(self, species: str) -> list[str]:
        data, _text = self._learnables()
        tm = self._tmhm_names()
        moves = data.get(self._learnable_key(species), [])
        return [m for m in moves if m in tm]

    def set_tmhm(self, species: str, moves: list[str]) -> list[str]:
        self._require(species)
        tm = self._tmhm_names()
        bad = [m for m in moves if m not in tm]
        if bad:
            raise ProjectError(f"not a TM/HM move: {', '.join(bad)}")
        data, text = self._learnables()
        key = self._learnable_key(species)
        current = data.get(key, [])
        rest = [m for m in current if m not in tm]
        data[key] = sorted(set(rest + moves), key=lambda m: (m not in tm, m))
        self._write_learnables(data, text)
        return self.get_tmhm(species)

    def get_tutor(self, species: str) -> list[str]:
        data, _text = self._learnables()
        tm = self._tmhm_names()
        return [m for m in data.get(self._learnable_key(species), []) if m not in tm]

    def set_tutor(self, species: str, moves: list[str]) -> list[str]:
        self._require(species)
        bad = [m for m in moves if m not in self.all_moves]
        if bad:
            raise ProjectError(f"unknown move: {', '.join(bad)}")
        data, text = self._learnables()
        key = self._learnable_key(species)
        tm = self._tmhm_names()
        current = data.get(key, [])
        keep = [m for m in current if m in tm]
        data[key] = sorted(set(keep + moves))
        self._write_learnables(data, text)
        return self.get_tutor(species)

    def _write_learnables(self, data: dict, original: str) -> None:
        indent = 4 if re.search(r'\n    "', original) else 2
        out = json.dumps(data, indent=indent, ensure_ascii=False) + "\n"
        with self.project.backup_session("teachable learnsets"):
            self.project.write(ALL_LEARNABLES_JSON, out)

    # --------------------------------------------------------------- egg
    def _egg_symbol(self, species: str) -> str:
        return f"s{camel(species)}EggMoveLearnset"

    def get_egg(self, species: str) -> list[str]:
        text = self.project.read(EGG_MOVES_H)
        sym = self._egg_symbol(species)
        m = re.search(rf"\b{re.escape(sym)}\s*\[\]\s*=\s*\{{", text)
        if not m:
            return []
        end = cparse.find_matching(text, m.end() - 1)
        body = text[m.end():end]
        return [x for x in re.findall(r"\bMOVE_\w+", body) if x != "MOVE_UNAVAILABLE"]

    def set_egg(self, species: str, moves: list[str]) -> list[str]:
        self._require(species)
        bad = [m for m in moves if m not in self.all_moves]
        if bad:
            raise ProjectError(f"unknown move: {', '.join(bad)}")
        sym = self._egg_symbol(species)
        text = self.project.read(EGG_MOVES_H)
        m = re.search(rf"\b{re.escape(sym)}\s*\[\]\s*=\s*\{{", text)
        body = "".join(f"    {mv},\n" for mv in moves) + "    MOVE_UNAVAILABLE,\n"
        if m:
            end = cparse.find_matching(text, m.end() - 1)
            text = text[:m.end()] + "\n" + body + text[end:]
        else:
            anchor = re.search(r"^#if P_FAMILY_", text, re.M)
            block = f"static const u16 {sym}[] = {{\n{body}}};\n\n"
            at = anchor.start() if anchor else len(text)
            text = text[:at] + block + text[at:]
        with self.project.backup_session(f"edit egg moves {species}"):
            self.project.write(EGG_MOVES_H, text)
        return self.get_egg(species)


class ExpansionEvolutionModel(EvolutionModel):
    def get(self, species: str) -> dict:
        self._require(species)
        fields = self.species._fields(species)  # noqa: SLF001
        slots = self._parse_evolutions(fields.get("evolutions", ""))
        while len(slots) < self.per_mon:
            slots.append({"method": "EVO_NONE", "param": "0", "target": "SPECIES_NONE"})
        return {
            "species": species,
            "slots": slots[:self.per_mon],
            "methods": [{"name": k, **v} for k, v in self.methods.items()],
            "max_slots": self.per_mon,
        }

    @staticmethod
    def _parse_evolutions(value: str) -> list[dict]:
        m = re.search(r"EVOLUTION\s*\((.*)\)\s*$", value.strip(), re.S)
        if not m:
            return []
        out = []
        for part in cparse.split_top_level(m.group(1)):
            part = part.strip()
            if not part.startswith("{"):
                continue
            end = cparse.find_matching(part, 0)
            fields = [x.strip() for x in cparse.split_top_level(part[1:end])]
            while len(fields) < 3:
                fields.append("0")
            out.append({"method": fields[0], "param": fields[1], "target": fields[2]})
        return out

    def _write(self, species: str, slots: list[dict]) -> None:
        active = [s for s in slots if s["method"] not in ("EVO_NONE", "0", "")]
        inner = ", ".join(f"{{{s['method']}, {s['param']}, {s['target']}}}" for s in active)
        value = f"EVOLUTION({inner})"

        def mutate(v: str) -> str:
            return cparse.set_or_insert_struct_field(v, "evolutions", value)

        with self.project.backup_session(f"edit evolutions {species}"):
            self.species._mutate_entry(species, mutate)  # noqa: SLF001
        self.species.reload()

    def _require(self, species: str) -> None:
        if species not in self.species.info_entries:
            raise ProjectError(f"unknown species: {species}")
