"""Evolution data and move-pool editing for pokeemerald species."""

from __future__ import annotations

import re
from typing import Optional

from . import cparse
from .constants import Constants
from .project import Project, ProjectError
from .species import SpeciesModel

EVOLUTION_H = "src/data/pokemon/evolution.h"
LEVEL_UP_LEARNSETS_H = "src/data/pokemon/level_up_learnsets.h"
LEVEL_UP_POINTERS_H = "src/data/pokemon/level_up_learnset_pointers.h"
TMHM_LEARNSETS_H = "src/data/pokemon/tmhm_learnsets.h"
TUTOR_LEARNSETS_H = "src/data/pokemon/tutor_learnsets.h"
EGG_MOVES_H = "src/data/pokemon/egg_moves.h"
TMHM_CONSTANTS_H = "include/constants/tms_hms.h"

MAX_LEVEL_UP_MOVES = 20
MAX_TUTOR_MOVES = 32
MAX_EGG_MOVES = 32

MOVE_DATA_H = "src/data/battle_moves.h"
MOVE_NAMES_H = "src/data/text/move_names.h"
CONTEST_MOVES_H = "src/data/contest_moves.h"
MOVE_DESCRIPTIONS_H = "src/data/text/move_descriptions.h"


def get_move_detail(project: Project, constants: Constants, const: str) -> dict:
    """All data attached to one move (battle, contest, name, description)."""
    if getattr(project, "profile", "master") == "expansion":
        from .expansion_moves import get_move_detail as _expansion
        return _expansion(project, constants, const)
    if const not in constants.moves().names():
        raise ProjectError(f"unknown move: {const}")
    battle = _table_entry_value(project, MOVE_DATA_H, "gBattleMoves[MOVES_COUNT]", const)
    contest = _table_entry_value(project, CONTEST_MOVES_H, "gContestMoves[MOVES_COUNT]", const)
    name = const.replace("MOVE_", "")
    if project.exists(MOVE_NAMES_H):
        text = project.read(MOVE_NAMES_H)
        try:
            start, end = cparse.find_table(text, "gMoveNames[MOVES_COUNT]")
        except ValueError:
            start = end = 0
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key == const:
                m = re.search(r'_\(\s*"(.*)"\s*\)', e.value, re.S)
                if m:
                    name = m.group(1)
                break
    desc = ""
    if project.exists(MOVE_DESCRIPTIONS_H):
        text = project.read(MOVE_DESCRIPTIONS_H)
        try:
            start, end = cparse.find_table(text, "gMoveDescriptionPointers")
        except ValueError:
            start = end = 0
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key == f"{const} - 1":
                desc = e.value.strip()
                break
    return {
        "const": const,
        "name": name,
        "battle": cparse.parse_struct_fields(battle or "{}"),
        "contest": cparse.parse_struct_fields(contest or "{}"),
        "description_symbol": desc,
    }


def _table_entry_value(project: Project, rel: str, marker: str, key: str) -> Optional[str]:
    if not project.exists(rel):
        return None
    text = project.read(rel)
    try:
        start, end = cparse.find_table(text, marker)
    except ValueError:
        return None
    for e in cparse.iter_table_entries(text[start:end]):
        if e.key == key:
            return e.value
    return None


def _evo_param_kind(method: str) -> str:
    if method.startswith("EVO_LEVEL") or method in ("EVO_LEVEL",):
        return "level"
    if method in ("EVO_ITEM", "EVO_TRADE_ITEM"):
        return "item"
    if method == "EVO_BEAUTY":
        return "beauty"
    if method.startswith("EVO_MODE"):
        return "mode"
    return "none"


class EvolutionModel:
    def __new__(cls, project: Project, constants: Constants,
                species: Optional[SpeciesModel] = None):
        if cls is EvolutionModel and getattr(project, "profile", "master") == "expansion":
            from .expansion_moves import ExpansionEvolutionModel
            return super().__new__(ExpansionEvolutionModel)
        return super().__new__(cls)

    def __init__(self, project: Project, constants: Constants,
                 species: Optional[SpeciesModel] = None):
        self.project = project
        self.constants = constants
        self.species = species or SpeciesModel(project, constants)
        self.methods = self._parse_methods()
        self.per_mon = self._parse_per_mon()

    def _parse_methods(self) -> dict[str, dict]:
        raw = self.constants._load_raw("include/constants/pokemon.h")  # noqa: SLF001
        values = self.constants._load_values("include/constants/pokemon.h")  # noqa: SLF001
        out = {}
        for name in raw:
            if name.startswith("EVO_") and not name.startswith("EVO_MODE"):
                out[name] = {"value": values.get(name), "param": _evo_param_kind(name)}
        return dict(sorted(out.items(), key=lambda kv: kv[1]["value"] if kv[1]["value"] is not None else 999))

    def _parse_per_mon(self) -> int:
        raw = self.constants._load_raw("include/constants/pokemon.h")  # noqa: SLF001
        try:
            return int(raw.get("EVOS_PER_MON", "5"))
        except ValueError:
            return 5

    # ------------------------------------------------------------------ read
    def get(self, species: str) -> dict:
        self._require(species)
        text = self.project.read(EVOLUTION_H)
        start, end = cparse.find_table(text, "gEvolutionTable[NUM_SPECIES]")
        entry = None
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key == species:
                entry = e
                break
        slots = []
        if entry is not None:
            slots = self._parse_entry(entry.value)
        while len(slots) < self.per_mon:
            slots.append({"method": "EVO_NONE", "param": "0", "target": "SPECIES_NONE"})
        return {
            "species": species,
            "slots": slots[:self.per_mon],
            "methods": [{"name": k, **v} for k, v in self.methods.items()],
            "max_slots": self.per_mon,
        }

    def _parse_entry(self, value: str) -> list[dict]:
        value = value.strip()
        if not value.startswith("{"):
            return []
        end = cparse.find_matching(value, 0)
        inner = value[1:end]
        out = []
        for part in cparse.split_top_level(inner):
            part = part.strip()
            if not part.startswith("{"):
                continue
            p_end = cparse.find_matching(part, 0)
            fields = [x.strip() for x in cparse.split_top_level(part[1:p_end])]
            while len(fields) < 3:
                fields.append("0")
            out.append({"method": fields[0], "param": fields[1], "target": fields[2]})
        return out

    # ------------------------------------------------------------------ edit
    def set_slot(self, species: str, slot: int, method: str, param: str,
                 target: str) -> dict:
        self._require(species)
        if method not in self.methods and method != "EVO_NONE":
            raise ProjectError(f"unknown evolution method: {method}")
        if method != "EVO_NONE" and target not in self.constants.species().names():
            raise ProjectError(f"unknown target species: {target}")
        kind = self.methods.get(method, {}).get("param", "none")
        if kind == "level":
            _check_int(param, 1, 100, "level")
        elif kind == "item":
            if param not in self.constants.items().names():
                raise ProjectError(f"unknown evolution item: {param}")
        elif kind == "beauty":
            _check_int(param, 0, 255, "beauty")
        else:
            try:
                param = str(int(param))
            except ValueError:
                param = "0"
        if not 0 <= slot < self.per_mon:
            raise ProjectError("evolution slot out of range")

        current = self.get(species)["slots"]
        current[slot] = {"method": method, "param": str(param), "target": target}
        self._write(species, current)
        return self.get(species)

    def _write(self, species: str, slots: list[dict]) -> None:
        active = [s for s in slots if s["method"] not in ("EVO_NONE", "0", "")]
        if active:
            inner = ", ".join(
                f"{{{s['method']}, {s['param']}, {s['target']}}}" for s in active)
            value = "{" + inner + "}"
        else:
            value = "{0}"
        text = self.project.read(EVOLUTION_H)
        start, end = cparse.find_table(text, "gEvolutionTable[NUM_SPECIES]")
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key == species:
                body = cparse.replace_span(body, e.start, e.end, value)
                break
        else:
            body = cparse.insert_before_close(
                body, len(body), f"    [{species}] = {value},")
        with self.project.backup_session(f"edit evolutions {species}"):
            self.project.write(EVOLUTION_H, text[:start] + body + text[end:])

    def _require(self, species: str) -> None:
        if species not in self.species.info_entries:
            raise ProjectError(f"unknown species: {species}")


class MovePoolModel:
    def __new__(cls, project: Project, constants: Constants,
                species: Optional[SpeciesModel] = None):
        if cls is MovePoolModel and getattr(project, "profile", "master") == "expansion":
            from .expansion_moves import ExpansionMovePoolModel
            return super().__new__(ExpansionMovePoolModel)
        if cls is MovePoolModel and getattr(project, "profile", "master") == "firered":
            from .firered import FireRedMovePoolModel
            return super().__new__(FireRedMovePoolModel)
        return super().__new__(cls)

    def __init__(self, project: Project, constants: Constants,
                 species: Optional[SpeciesModel] = None):
        self.project = project
        self.constants = constants
        self.species = species or SpeciesModel(project, constants)
        self.all_moves = constants.moves().names()
        self.tmhm_moves = self._parse_tmhm_list()
        self.tutor_moves = self._parse_tutor_list()

    # --------------------------------------------------------------- shared
    def _parse_tmhm_list(self) -> list[str]:
        text = self.project.read(TMHM_CONSTANTS_H)
        out = []
        for m in re.finditer(r"\bF\((\w+)\)", text):
            out.append("MOVE_" + m.group(1))
        return out

    def _parse_tutor_list(self) -> list[dict]:
        text = self.project.read(TUTOR_LEARNSETS_H)
        start, end = cparse.find_table(text, "gTutorMoves[TUTOR_MOVE_COUNT]")
        out = []
        for e in cparse.iter_table_entries(text[start:end]):
            out.append({"key": e.key, "move": e.value.strip()})
        return out

    def _require(self, species: str) -> None:
        if species not in self.species.info_entries:
            raise ProjectError(f"unknown species: {species}")

    # ------------------------------------------------------------------ read
    def get(self, species: str) -> dict:
        self._require(species)
        return {
            "species": species,
            "level_up": self.get_level_up(species),
            "tmhm": self.get_tmhm(species),
            "tutor": self.get_tutor(species),
            "egg": self.get_egg(species),
            "tmhm_options": self.tmhm_moves,
            "tutor_options": [t["move"] for t in self.tutor_moves],
            "max_level_up": MAX_LEVEL_UP_MOVES,
            "max_tutor": MAX_TUTOR_MOVES,
            "max_egg": MAX_EGG_MOVES,
        }

    def _pointer_symbol(self, species: str) -> Optional[str]:
        return self.species.learnset.get(species)

    def _shared_count(self, symbol: str) -> int:
        return sum(1 for v in self.species.learnset.values() if v == symbol)

    def get_level_up(self, species: str) -> dict:
        symbol = self._pointer_symbol(species)
        rows = []
        if symbol:
            text = self.project.read(LEVEL_UP_LEARNSETS_H)
            body = self._array_body(text, symbol)
            for part in cparse.split_top_level(body):
                m = re.match(r"LEVEL_UP_MOVE\(\s*(\d+)\s*,\s*(MOVE_\w+)\s*\)", part.strip())
                if m:
                    rows.append({"level": int(m.group(1)), "move": m.group(2)})
        return {"symbol": symbol, "rows": rows,
                "shared_by": self._shared_count(symbol) if symbol else 0}

    def _array_body(self, text: str, symbol: str) -> str:
        m = re.search(rf"\b{re.escape(symbol)}\s*\[\]\s*=\s*\{{", text)
        if not m:
            raise ProjectError(f"learnset array not found: {symbol}")
        brace = m.end() - 1
        end = cparse.find_matching(text, brace)
        if end == -1:
            raise ProjectError(f"unbalanced learnset array: {symbol}")
        return text[brace + 1:end]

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
            raise ProjectError("species has no learnset pointer")
        text = self.project.read(LEVEL_UP_LEARNSETS_H)
        with self.project.backup_session(f"edit level-up moves {species}"):
            if self._shared_count(symbol) > 1:
                new_symbol = self._fork_symbol(symbol)
                m = re.search(rf"\b{re.escape(symbol)}\s*\[\]\s*=\s*\{{", text)
                end = cparse.find_matching(text, m.end() - 1)
                semi = text.find(";", end)
                if semi == -1:
                    raise ProjectError("malformed learnset array (no semicolon)")
                new_array = ("\nstatic const u16 " + new_symbol + "[] = {\n"
                             + "".join(f"    LEVEL_UP_MOVE({r['level']:2d}, {r['move']}),\n" for r in clean)
                             + "    LEVEL_UP_END\n};\n")
                text = text[:semi + 1] + new_array + text[semi + 1:]
                symbol = new_symbol
                self._set_pointer(species, symbol)
            else:
                m = re.search(rf"\b{re.escape(symbol)}\s*\[\]\s*=\s*\{{", text)
                end = cparse.find_matching(text, m.end() - 1)
                new_body = "\n" + "".join(
                    f"    LEVEL_UP_MOVE({r['level']:2d}, {r['move']}),\n" for r in clean
                ) + "    LEVEL_UP_END\n"
                text = text[:m.end()] + new_body + text[end:]
            self.project.write(LEVEL_UP_LEARNSETS_H, text)
        self.species.reload()
        return self.get_level_up(species)

    def _fork_symbol(self, base: str) -> str:
        existing = set(re.findall(r"\bs\w+LevelUpLearnset\b",
                                  self.project.read(LEVEL_UP_LEARNSETS_H)))
        stem = base.replace("LevelUpLearnset", "")
        n = 1
        while f"{stem}Custom{n}LevelUpLearnset" in existing:
            n += 1
        return f"{stem}Custom{n}LevelUpLearnset"

    def _set_pointer(self, species: str, symbol: str) -> None:
        text = self.project.read(LEVEL_UP_POINTERS_H)
        start, end = cparse.find_table(text, "gLevelUpLearnsets[NUM_SPECIES]")
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key == species:
                body = cparse.replace_span(body, e.start, e.end, symbol)
                break
        self.project.write(LEVEL_UP_POINTERS_H, text[:start] + body + text[end:])

    def get_tmhm(self, species: str) -> list[str]:
        text = self.project.read(TMHM_LEARNSETS_H)
        start, end = cparse.find_table(text, "gTMHMLearnsets[NUM_SPECIES]")
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key == species:
                return ["MOVE_" + name for name in re.findall(r"\.(\w+)\s*=\s*TRUE", e.value)]
        return []

    def set_tmhm(self, species: str, moves: list[str]) -> list[str]:
        self._require(species)
        allowed = set(self.tmhm_moves)
        bad = [m for m in moves if m not in allowed]
        if bad:
            raise ProjectError(f"not a TM/HM move: {', '.join(bad)}")
        selected = sorted(set(moves), key=self.tmhm_moves.index)
        if selected:
            value = "{ .learnset = {\n" + "".join(
                f"        .{m[5:]} = TRUE,\n" for m in selected) + "    } }"
        else:
            value = "{}"
        text = self.project.read(TMHM_LEARNSETS_H)
        start, end = cparse.find_table(text, "gTMHMLearnsets[NUM_SPECIES]")
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key == species:
                body = cparse.replace_span(body, e.start, e.end, value)
                break
        else:
            body = cparse.insert_before_close(body, len(body), f"    [{species}] = {value},")
        with self.project.backup_session(f"edit TM/HM moves {species}"):
            self.project.write(TMHM_LEARNSETS_H, text[:start] + body + text[end:])
        return self.get_tmhm(species)

    def get_tutor(self, species: str) -> list[str]:
        text = self.project.read(TUTOR_LEARNSETS_H)
        start, end = cparse.find_table(text, "sTutorLearnsets[]")
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key == species:
                return re.findall(r"TUTOR\((MOVE_\w+)\)", e.value)
        return []

    def set_tutor(self, species: str, moves: list[str]) -> list[str]:
        self._require(species)
        allowed = {t["move"] for t in self.tutor_moves}
        bad = [m for m in moves if m not in allowed]
        if bad:
            raise ProjectError(f"not a tutor move: {', '.join(bad)}")
        selected = list(dict.fromkeys(moves))
        if len(selected) > MAX_TUTOR_MOVES:
            raise ProjectError(f"at most {MAX_TUTOR_MOVES} tutor moves")
        value = "(" + "\n                                | ".join(
            f"TUTOR({m})" for m in selected) + ")" if selected else "(0)"
        text = self.project.read(TUTOR_LEARNSETS_H)
        start, end = cparse.find_table(text, "sTutorLearnsets[]")
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key == species:
                body = cparse.replace_span(body, e.start, e.end, value)
                break
        else:
            body = cparse.insert_before_close(body, len(body), f"    [{species}] = {value},")
        with self.project.backup_session(f"edit tutor moves {species}"):
            self.project.write(TUTOR_LEARNSETS_H, text[:start] + body + text[end:])
        return self.get_tutor(species)

    def get_egg(self, species: str) -> list[str]:
        text = self.project.read(EGG_MOVES_H)
        suffix = species[8:]
        m = re.search(rf"egg_moves\(\s*{re.escape(suffix)}\s*,([^)]*)\)", text, re.S)
        if not m:
            return []
        return [x.strip() for x in m.group(1).split(",") if x.strip().startswith("MOVE_")]

    def set_egg(self, species: str, moves: list[str]) -> list[str]:
        self._require(species)
        bad = [m for m in moves if m not in self.all_moves]
        if bad:
            raise ProjectError(f"unknown move: {', '.join(bad)}")
        if len(moves) > MAX_EGG_MOVES:
            raise ProjectError(f"at most {MAX_EGG_MOVES} egg moves")
        suffix = species[8:]
        text = self.project.read(EGG_MOVES_H)
        m = re.search(rf"egg_moves\(\s*{re.escape(suffix)}\s*,([^)]*)\)", text, re.S)
        if moves:
            block = (f"egg_moves({suffix},\n"
                     + "".join(f"              {mv},\n" for mv in moves).rstrip(",\n") + ")")
            if m:
                text = text[:m.start()] + block + text[m.end():]
            else:
                term = text.find("EGG_MOVES_TERMINATOR")
                if term == -1:
                    raise ProjectError("egg move terminator not found")
                line = text.rfind("\n", 0, term) + 1
                text = text[:line] + "    " + block + ",\n\n" + text[line:]
        elif m:
            # remove the whole block and its trailing comma/blank line
            s = m.start()
            e = m.end()
            while e < len(text) and text[e] in " \t\r\n,":
                e += 1
            text = text[:s] + text[e:]
        with self.project.backup_session(f"edit egg moves {species}"):
            self.project.write(EGG_MOVES_H, text)
        return self.get_egg(species)


def _check_int(value, lo: int, hi: int, label: str) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        raise ProjectError(f"{label} must be an integer")
    if not lo <= v <= hi:
        raise ProjectError(f"{label} must be {lo}..{hi}")
    return v
