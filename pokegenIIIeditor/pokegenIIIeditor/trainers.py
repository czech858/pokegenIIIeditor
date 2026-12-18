"""Trainer and trainer-party editing (trainers.h / trainer_parties.h)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import cparse
from .constants import Constants
from .project import Project, ProjectError

TRAINERS_H = "src/data/trainers.h"
PARTIES_H = "src/data/trainer_parties.h"
OPPONENTS_H = "include/constants/opponents.h"

PARTY_MACROS = {
    "NO_ITEM_DEFAULT_MOVES": ("TrainerMonNoItemDefaultMoves", False, False),
    "NO_ITEM_CUSTOM_MOVES": ("TrainerMonNoItemCustomMoves", False, True),
    "ITEM_DEFAULT_MOVES": ("TrainerMonItemDefaultMoves", True, False),
    "ITEM_CUSTOM_MOVES": ("TrainerMonItemCustomMoves", True, True),
}

PARTY_FIELDS = {
    "TrainerMonNoItemDefaultMoves": ["iv", "lvl", "species"],
    "TrainerMonItemDefaultMoves": ["iv", "lvl", "species", "heldItem"],
    "TrainerMonNoItemCustomMoves": ["iv", "lvl", "species", "moves"],
    "TrainerMonItemCustomMoves": ["iv", "lvl", "species", "heldItem", "moves"],
}

MAX_PARTY = 6


@dataclass
class PartyMon:
    fields: dict[str, str] = field(default_factory=dict)


@dataclass
class Trainer:
    const: str
    id: Optional[int]
    fields: dict[str, str] = field(default_factory=dict)
    party_macro: Optional[str] = None
    party_symbol: Optional[str] = None
    party_type: Optional[str] = None
    mons: list[PartyMon] = field(default_factory=list)

    def summary(self) -> dict:
        name = self.fields.get("trainerName", "")
        m = re.search(r'_\(\s*"(.*)"\s*\)', name)
        return {
            "const": self.const,
            "id": self.id,
            "name": m.group(1) if m else name,
            "class": self.fields.get("trainerClass", ""),
            "pic": self.fields.get("trainerPic", ""),
            "party_size": len(self.mons),
            "party_symbol": self.party_symbol,
            "party_type": self.party_type,
        }


class TrainerModel:
    def __new__(cls, project: Project, constants: Optional[Constants] = None):
        if cls is TrainerModel and getattr(project, "profile", "master") == "expansion":
            from .expansion_trainers import ExpansionTrainerModel
            return super().__new__(ExpansionTrainerModel)
        return super().__new__(cls)

    def __init__(self, project: Project, constants: Optional[Constants] = None):
        self.project = project
        self.constants = constants or Constants(project)
        self.reload()

    def reload(self) -> None:
        self.trainer_consts = self._parse_opponents()
        self.trainers: dict[str, Trainer] = {}
        self.parties: dict[str, dict] = {}
        self._load_parties()
        self._load_trainers()

    def _parse_opponents(self) -> dict[str, int]:
        text = self.project.read(OPPONENTS_H)
        raw = {}
        for line in text.splitlines():
            m = re.match(r"\s*#define\s+(TRAINER_\w+)\s+(\d+)", line)
            if m:
                raw[m.group(1)] = int(m.group(2))
        return raw

    def _load_parties(self) -> None:
        text = self.project.read(PARTIES_H)
        for m in re.finditer(r"static const struct (\w+) (sParty_\w+)\[\]\s*=\s*\{", text):
            brace = m.end() - 1
            end = cparse.find_matching(text, brace)
            if end == -1:
                continue
            body = text[brace + 1:end]
            mons = []
            for s, e in _iter_anonymous_structs(body):
                mons.append(PartyMon(cparse.parse_struct_fields(body[s:e])))
            self.parties[m.group(2)] = {
                "type": m.group(1),
                "mons": mons,
                "start": brace + 1,
                "end": end,
                "file_text_len": len(text),
            }

    def _load_trainers(self) -> None:
        text = self.project.read(TRAINERS_H)
        start, end = cparse.find_table(text, "gTrainers[]")
        for e in cparse.iter_table_entries(text[start:end]):
            fields = cparse.parse_struct_fields(e.value)
            party = fields.get("party", "")
            macro = symbol = None
            m = re.match(r"(\w+)\s*\(\s*(sParty_\w+)\s*\)", party)
            if m:
                macro, symbol = m.group(1), m.group(2)
            party_type = PARTY_MACROS.get(macro, (None, False, False))[0] if macro else None
            mons = list(self.parties.get(symbol, {}).get("mons", [])) if symbol in self.parties else []
            self.trainers[e.key] = Trainer(
                const=e.key,
                id=self.trainer_consts.get(e.key),
                fields=fields,
                party_macro=macro,
                party_symbol=symbol,
                party_type=party_type,
                mons=mons,
            )

    # ------------------------------------------------------------------ read
    def list(self) -> list[dict]:
        return [t.summary() for t in self.trainers.values() if t.const != "TRAINER_NONE"]

    def detail(self, const: str) -> dict:
        t = self._trainer(const)
        name = t.fields.get("trainerName", "")
        m = re.search(r'_\(\s*"(.*)"\s*\)', name)
        return {
            "const": t.const,
            "id": t.id,
            "name": m.group(1) if m else name,
            "fields": t.fields,
            "party_macro": t.party_macro,
            "party_symbol": t.party_symbol,
            "party_type": t.party_type,
            "party_fields": PARTY_FIELDS.get(t.party_type or "", []),
            "mons": [mon.fields for mon in t.mons],
            "max_party": MAX_PARTY,
        }

    def _trainer(self, const: str) -> Trainer:
        if const not in self.trainers:
            raise ProjectError(f"unknown trainer: {const}")
        return self.trainers[const]

    # ------------------------------------------------------------------ edit
    def update_trainer(self, const: str, fields: dict[str, str]) -> dict:
        t = self._trainer(const)
        allowed = {"trainerClass", "trainerPic", "encounterMusic_gender",
                   "trainerName", "doubleBattle", "aiFlags", "items"}
        unknown = set(fields) - allowed
        if unknown:
            raise ProjectError(f"unsupported trainer fields: {', '.join(sorted(unknown))}")
        text = self.project.read(TRAINERS_H)
        start, end = cparse.find_table(text, "gTrainers[]")
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key != const:
                continue
            val = e.value
            for fname, fval in fields.items():
                if fname == "trainerName":
                    if not re.fullmatch(r"[A-Za-z0-9 .'\-]{0,10}", fval):
                        raise ProjectError("trainer name must be 0-10 plain characters")
                    fval = f'_("{fval}")'
                val = cparse.set_struct_field(val, fname, fval)
            body = cparse.replace_span(body, e.start, e.end, val)
            break
        else:
            raise ProjectError(f"trainer not found: {const}")
        with self.project.backup_session(f"edit trainer {const}"):
            self.project.write(TRAINERS_H, text[:start] + body + text[end:])
        self.reload()
        return self.detail(const)

    def update_mon(self, const: str, index: int, fields: dict[str, str]) -> dict:
        t = self._trainer(const)
        if not t.party_symbol or index >= len(t.mons):
            raise ProjectError("no such party slot")
        ptype = t.party_type or ""
        allowed = PARTY_FIELDS[ptype]
        unknown = set(fields) - set(allowed)
        if unknown:
            raise ProjectError(f"unsupported party fields for {ptype}: {', '.join(sorted(unknown))}")
        self._validate_mon(fields)
        text = self.project.read(PARTIES_H)
        block = self._find_party_block(text, t.party_symbol)
        spans = list(_iter_anonymous_structs(block["body"]))
        if index >= len(spans):
            raise ProjectError("party slot out of range")
        s, e = spans[index]
        val = block["body"][s:e]
        for fname, fval in fields.items():
            val = cparse.set_struct_field(val, fname, fval)
        new_body = cparse.replace_span(block["body"], s, e, val)
        text = text[:block["body_start"]] + new_body + text[block["body_end"]:]
        with self.project.backup_session(f"edit trainer party {const}#{index}"):
            self.project.write(PARTIES_H, text)
        self.reload()
        return self.detail(const)

    def add_mon(self, const: str, mon: dict[str, str]) -> dict:
        t = self._trainer(const)
        if len(t.mons) >= MAX_PARTY:
            raise ProjectError(f"party is full ({MAX_PARTY} Pokémon max)")
        self._validate_mon(mon)
        text = self.project.read(PARTIES_H)
        if t.party_symbol:
            block = self._find_party_block(text, t.party_symbol)
            fields = self._mon_fields(t.party_type or "TrainerMonNoItemDefaultMoves", mon)
            entry = _format_mon(fields)
            body = cparse.insert_before_close(block["body"], len(block["body"]), entry)
            text = text[:block["body_start"]] + body + text[block["body_end"]:]
            with self.project.backup_session(f"add party mon to {const}"):
                self.project.write(PARTIES_H, text)
        else:
            self._create_party(const, mon)
        self.reload()
        return self.detail(const)

    def remove_mon(self, const: str, index: int) -> dict:
        t = self._trainer(const)
        if not t.party_symbol or index >= len(t.mons):
            raise ProjectError("no such party slot")
        text = self.project.read(PARTIES_H)
        block = self._find_party_block(text, t.party_symbol)
        spans = list(_iter_anonymous_structs(block["body"]))
        s, e = spans[index]
        # Remove the initializer and the following comma/whitespace.
        after = e
        while after < len(block["body"]) and block["body"][after] in " \t\r\n,":
            after += 1
        # Keep one separating comma before the next entry.
        new_body = cparse.replace_span(block["body"], s, after, "")
        text = text[:block["body_start"]] + new_body + text[block["body_end"]:]
        with self.project.backup_session(f"remove party mon from {const}"):
            self.project.write(PARTIES_H, text)
            if len(t.mons) == 1:
                self._clear_party(const)
        self.reload()
        return self.detail(const)

    # --------------------------------------------------------------- helpers
    def _validate_mon(self, mon: dict[str, str]) -> None:
        species = mon.get("species")
        if species is not None and species not in self.constants.species().names():
            raise ProjectError(f"unknown species: {species}")
        if "lvl" in mon:
            try:
                lvl = int(mon["lvl"])
            except ValueError:
                raise ProjectError("level must be an integer")
            if not 1 <= lvl <= 100:
                raise ProjectError("level must be 1..100")
        if "iv" in mon:
            try:
                iv = int(mon["iv"])
            except ValueError:
                raise ProjectError("iv must be an integer")
            if not 0 <= iv <= 255:
                raise ProjectError("iv must be 0..255")
        if "heldItem" in mon and mon["heldItem"] not in self.constants.items().names():
            raise ProjectError(f"unknown item: {mon['heldItem']}")
        if "moves" in mon:
            moves = _list_value(mon["moves"])
            if len(moves) > 4:
                raise ProjectError("at most four moves")
            for mv in moves:
                if mv not in self.constants.moves().names():
                    raise ProjectError(f"unknown move: {mv}")

    def _mon_fields(self, ptype: str, mon: dict[str, str]) -> dict[str, str]:
        out = {
            "iv": str(mon.get("iv", 0)),
            "lvl": str(mon.get("lvl", 5)),
            "species": mon.get("species", "SPECIES_NONE"),
        }
        if "heldItem" in PARTY_FIELDS[ptype]:
            out["heldItem"] = mon.get("heldItem", "ITEM_NONE")
        if "moves" in PARTY_FIELDS[ptype]:
            moves = mon.get("moves") or []
            if isinstance(moves, str):
                moves = _list_value(moves)
            moves = list(moves)[:4]
            moves += ["MOVE_NONE"] * (4 - len(moves))
            out["moves"] = "{" + ", ".join(moves) + "}"
        return out

    def _create_party(self, const: str, mon: dict[str, str]) -> None:
        symbol = "sParty_" + "".join(p.capitalize() for p in const[8:].split("_")) + "Custom"
        suffix = 2
        base = symbol
        while symbol in self.parties:
            symbol = f"{base}{suffix}"
            suffix += 1
        ptype = "TrainerMonNoItemDefaultMoves"
        fields = self._mon_fields(ptype, mon)
        array = (f"\nstatic const struct {ptype} {symbol}[] = {{\n"
                 f"{_format_mon(fields)}\n}};\n")
        text = self.project.read(PARTIES_H)
        if not text.endswith("\n"):
            text += "\n"
        text += array
        with self.project.backup_session(f"create party for {const}"):
            self.project.write(PARTIES_H, text)
            self._set_party_macro(const, "NO_ITEM_DEFAULT_MOVES", symbol)

    def _set_party_macro(self, const: str, macro: str, symbol: str) -> None:
        text = self.project.read(TRAINERS_H)
        start, end = cparse.find_table(text, "gTrainers[]")
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key != const:
                continue
            val = e.value
            brace = val.find("{")
            inner = val[brace + 1:cparse.find_matching(val, brace)] if brace != -1 else ""
            for fname in ("partyFlags", "partySize", "party"):
                for f in cparse.iter_struct_fields(inner):
                    if f.name == fname:
                        # remove the field including its trailing comma
                        s = f.start - len(f".{fname} = ") - 1
                        end_f = f.end
                        while end_f < len(inner) and inner[end_f] in " \t\r\n,":
                            end_f += 1
                        inner = inner[:s] + inner[end_f:]
                        break
            inner = inner.rstrip()
            if not inner.endswith(","):
                inner += ","
            inner += f"\n        .party = {macro}({symbol}),\n    "
            val = "{" + inner + "}"
            body = cparse.replace_span(body, e.start, e.end, val)
            break
        else:
            raise ProjectError(f"trainer not found: {const}")
        self.project.write(TRAINERS_H, text[:start] + body + text[end:])

    def _clear_party(self, const: str) -> None:
        text = self.project.read(TRAINERS_H)
        start, end = cparse.find_table(text, "gTrainers[]")
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key != const:
                continue
            val = e.value
            brace = val.find("{")
            inner = val[brace + 1:cparse.find_matching(val, brace)]
            for fname in ("partyFlags", "partySize", "party"):
                for f in list(cparse.iter_struct_fields(inner)):
                    if f.name == fname:
                        s = f.start - len(f".{fname} = ") - 1
                        end_f = f.end
                        while end_f < len(inner) and inner[end_f] in " \t\r\n,":
                            end_f += 1
                        inner = inner[:s] + inner[end_f:]
                        break
            inner = inner.rstrip()
            if not inner.endswith(","):
                inner += ","
            inner += ("\n        .partySize = 0,\n"
                      "        .party = {.NoItemDefaultMoves = NULL},\n    ")
            body = cparse.replace_span(body, e.start, e.end, "{" + inner + "}")
            break
        self.project.write(TRAINERS_H, text[:start] + body + text[end:])

    def _find_party_block(self, text: str, symbol: str) -> dict:
        m = re.search(rf"static const struct (\w+) {re.escape(symbol)}\[\]\s*=\s*\{{", text)
        if not m:
            raise ProjectError(f"party array not found: {symbol}")
        brace = m.end() - 1
        end = cparse.find_matching(text, brace)
        return {
            "type": m.group(1),
            "body": text[brace + 1:end],
            "body_start": brace + 1,
            "body_end": end,
        }


def _iter_anonymous_structs(body: str):
    i = 0
    n = len(body)
    while i < n:
        i = cparse._skip_ws_comments(body, i)  # noqa: SLF001 - same package helper
        if i >= n:
            return
        if body[i] == "{":
            end = cparse.find_matching(body, i)
            if end == -1:
                return
            yield i, end + 1
            i = end + 1
            # skip comma
            j = cparse._skip_ws_comments(body, i)  # noqa: SLF001
            if j < n and body[j] == ",":
                i = j + 1
        else:
            j = cparse.find_top_level(body, ",", i)
            if j == -1:
                return
            i = j + 1


def _format_mon(fields: dict[str, str]) -> str:
    lines = ["    {"]
    for name, val in fields.items():
        lines.append(f"    .{name} = {val},")
    lines.append("    }")
    return "\n".join(lines)


def _list_value(value) -> list[str]:
    if isinstance(value, list):
        return value
    value = str(value).strip()
    if value.startswith("{") and value.endswith("}"):
        return [p.strip() for p in cparse.split_top_level(value[1:-1]) if p.strip()]
    return [p.strip() for p in value.split(",") if p.strip()]
