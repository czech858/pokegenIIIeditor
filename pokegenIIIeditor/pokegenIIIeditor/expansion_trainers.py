"""Trainer editing for pokeemerald-expansion's Showdown-style ``.party`` files."""

from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Optional

from . import cparse
from .constants import Constants
from .project import Project, ProjectError
from .trainers import MAX_PARTY, TrainerModel

OPPONENTS_H = "include/constants/opponents.h"

MON_KEYS = {
    "Level", "IVs", "EVs", "Ball", "Happiness", "Nature", "Shiny", "Ability",
    "Tera Type", "Dynamax Level", "Gigantamax Factor", "Friendship", "Gender",
}
HEADER_DISPLAY = [
    "Name", "Class", "Pic", "Gender", "Music", "Items", "Double Battle", "AI",
    "Mugshot", "Multi Party", "Starting Status",
]
IV_STATS = ["HP", "Atk", "Def", "SpA", "SpD", "Spe"]

_SPECIES_MAPS: dict[str, tuple[dict[str, str], dict[str, str]]] = {}


def _norm(value: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", value.upper()).strip("_")


def _species_maps(project: Project) -> tuple[dict[str, str], dict[str, str]]:
    """(display-lower -> SPECIES_*) and (SPECIES_* -> display) for a checkout."""
    key = str(project.root)
    if key in _SPECIES_MAPS:
        return _SPECIES_MAPS[key]
    by_name: dict[str, str] = {}
    by_const: dict[str, str] = {}
    files = [str(p.relative_to(project.root)).replace("\\", "/")
             for p in sorted(project.root.glob("src/data/pokemon/species_info/gen_*_families.h"))]
    if not files:
        files = ["src/data/pokemon/species_info.h"]
    for rel in files:
        try:
            text = project.read(rel)
        except Exception:
            continue
        for e in cparse.iter_designated_entries(text):
            if not e.key.startswith("SPECIES_"):
                continue
            m = re.search(r'\.speciesName\s*=\s*_\(\s*"([^"]*)"', e.value)
            if m:
                by_name.setdefault(m.group(1).lower(), e.key)
                by_const.setdefault(e.key, m.group(1))
    _SPECIES_MAPS[key] = (by_name, by_const)
    return _SPECIES_MAPS[key]


def _display(prefix: str, const: str) -> str:
    return const[len(prefix):].replace("_", " ").title() if const.startswith(prefix) else const


@dataclass
class ExpPartyMon:
    species: str = "SPECIES_NONE"
    nickname: Optional[str] = None
    gender: Optional[str] = None
    item: str = "ITEM_NONE"
    props: "OrderedDict[str, str]" = field(default_factory=OrderedDict)
    moves: list[str] = field(default_factory=list)


@dataclass
class ExpTrainer:
    const: str
    rel: str
    header: "OrderedDict[str, str]" = field(default_factory=OrderedDict)
    mons: list[ExpPartyMon] = field(default_factory=list)
    start: int = 0
    end: int = 0
    id: Optional[int] = None


class ExpansionTrainerModel(TrainerModel):
    def reload(self) -> None:
        self.trainer_consts = self._parse_opponents()
        self.files: dict[str, list[str]] = {}
        self.trainers: dict[str, ExpTrainer] = {}
        self.parties: dict[str, dict] = {}
        for rel in self._party_files():
            text = self.project.read(rel)
            lines = text.splitlines(keepends=True)
            self.files[rel] = lines
            for tr in self._parse_file(rel, lines):
                self.trainers[tr.const] = tr

    def _party_files(self) -> list[str]:
        return [str(p.relative_to(self.project.root)).replace("\\", "/")
                for p in sorted(self.project.root.glob("src/data/**/*.party"))
                if "debug" not in p.name]

    def _parse_opponents(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for rel in ("include/constants/opponents.h",
                    "include/constants/opponents_frlg.h",
                    "include/constants/battle_partner.h"):
            if not self.project.exists(rel):
                continue
            for line in self.project.read(rel).splitlines():
                m = re.match(r"\s*#define\s+((?:TRAINER|PARTNER|DEBUG_TRAINER)\w*)\s+(\d+)", line)
                if m:
                    out[m.group(1)] = int(m.group(2))
        return out

    # ---------------------------------------------------------------- parse
    def _parse_file(self, rel: str, lines: list[str]):
        starts = [i for i, l in enumerate(lines) if l.startswith("=== ")]
        for n, start in enumerate(starts):
            end = starts[n + 1] if n + 1 < len(starts) else len(lines)
            m = re.match(r"===\s*(\w+)\s*===", lines[start].strip())
            if not m:
                continue
            tr = ExpTrainer(const=m.group(1), rel=rel, start=start, end=end)
            tr.id = self.trainer_consts.get(tr.const)
            self._parse_section(tr, lines[start + 1:end])
            yield tr

    def _parse_section(self, tr: ExpTrainer, body: list[str]) -> None:
        mon: Optional[ExpPartyMon] = None
        in_mons = False
        in_comment = False
        for line in body:
            s = line.strip()
            if in_comment:
                if "*/" in s:
                    in_comment = False
                continue
            if s.startswith("/*"):
                if "*/" not in s:
                    in_comment = True
                continue
            if s.startswith("//") or not s:
                if not s:
                    mon = None
                continue
            if s.startswith("- "):
                if mon is not None:
                    mv = s[2:].strip()
                    mon.moves.append(self._move_const(mv))
                continue
            if ":" in line and not line.startswith(" "):
                key, val = line.split(":", 1)
                key, val = key.strip(), val.strip()
                if key in MON_KEYS and in_mons:
                    if mon is None:
                        mon = ExpPartyMon()
                        tr.mons.append(mon)
                    mon.props[key] = val
                    continue
                if not in_mons:
                    tr.header[key] = val
                    continue
            if in_mons:
                nm = re.match(r"^(\w+)\s+Nature$", s)
                if nm:
                    if mon is None:
                        mon = ExpPartyMon()
                        tr.mons.append(mon)
                    mon.props["Nature"] = nm.group(1)
                    continue
            # Anything else starts a Pokémon.
            in_mons = True
            mon = self._parse_mon_header(s)
            tr.mons.append(mon)

    def _parse_mon_header(self, raw: str) -> ExpPartyMon:
        mon = ExpPartyMon()
        item = None
        if "@" in raw:
            raw, item = raw.split("@", 1)
            item = item.strip()
        raw = raw.strip()
        m = re.match(r"^(.*?)\s*\((SPECIES_\w+|[^)]+)\)\s*(?:\(([MF])\))?\s*$", raw)
        if m:
            prefix, sp, gender = m.group(1).strip(), m.group(2).strip(), m.group(3)
            if prefix and not prefix.upper().startswith("SPECIES_"):
                mon.nickname = prefix
            raw = sp
            mon.gender = gender
        else:
            m = re.match(r"^(.*?)\s*\((?:([MF]))\)\s*$", raw)
            if m:
                raw, mon.gender = m.group(1).strip(), m.group(2)
        mon.species = self._species_const(raw)
        if item:
            mon.item = self._item_const(item)
        return mon

    def _species_const(self, raw: str) -> str:
        raw = raw.strip()
        if raw.startswith("SPECIES_"):
            return raw
        by_name, _ = _species_maps(self.project)
        hit = by_name.get(raw.lower())
        if hit:
            return hit
        return "SPECIES_" + _norm(raw)

    def _move_const(self, raw: str) -> str:
        return raw if raw.startswith("MOVE_") else "MOVE_" + _norm(raw)

    def _item_const(self, raw: str) -> str:
        return raw if raw.startswith("ITEM_") else "ITEM_" + _norm(raw)

    # ------------------------------------------------------------------ read
    def list(self) -> list[dict]:
        return [{
            "const": t.const,
            "id": self.trainer_consts.get(t.const),
            "name": t.header.get("Name", ""),
            "class": t.header.get("Class", ""),
            "pic": t.header.get("Pic", ""),
            "party_size": len(t.mons),
            "party_symbol": None,
            "party_type": "ExpansionParty",
        } for t in self.trainers.values() if t.const != "TRAINER_NONE"]

    def detail(self, const: str) -> dict:
        t = self._trainer(const)
        header = t.header
        fields = {
            "trainerName": header.get("Name", ""),
            "trainerClass": self._as_const("TRAINER_CLASS_", header.get("Class", "")),
            "trainerPic": self._as_const("TRAINER_PIC_", header.get("Pic", "")),
            "encounterMusic_gender": self._as_const(
                "TRAINER_ENCOUNTER_MUSIC_", header.get("Music", "")),
            "aiFlags": ", ".join(self._as_const("AI_FLAG_", x.strip())
                                 for x in header.get("AI", "").split("/") if x.strip()),
            "items": ", ".join(self._as_const("ITEM_", x.strip())
                               for x in header.get("Items", "").split("/") if x.strip()),
            "doubleBattle": "TRUE" if header.get("Double Battle", "No").lower() in (
                "yes", "true") else "FALSE",
        }
        mons = []
        for mon in t.mons:
            iv = 0
            m = re.search(r"\d+", mon.props.get("IVs", ""))
            if m:
                iv = int(m.group(0))
            mons.append({
                "species": mon.species,
                "lvl": mon.props.get("Level", "5"),
                "iv": iv,
                "heldItem": mon.item,
                "moves": "{" + ", ".join(mon.moves) + "}" if mon.moves else "",
                "raw": dict(mon.props),
            })
        return {
            "const": t.const,
            "id": self.trainer_consts.get(t.const),
            "name": header.get("Name", ""),
            "fields": fields,
            "party_macro": None,
            "party_symbol": None,
            "party_type": "ExpansionParty",
            "party_fields": ["species", "lvl", "iv", "moves", "heldItem"],
            "mons": mons,
            "max_party": MAX_PARTY,
        }

    @staticmethod
    def _as_const(prefix: str, display: str) -> str:
        if not display:
            return ""
        if display.startswith(prefix):
            return display
        return prefix + _norm(display)

    def _trainer(self, const: str) -> ExpTrainer:
        if const not in self.trainers:
            raise ProjectError(f"unknown trainer: {const}")
        return self.trainers[const]

    # ------------------------------------------------------------------ edit
    def update_trainer(self, const: str, fields: dict[str, str]) -> dict:
        t = self._trainer(const)
        mapping = {
            "trainerName": "Name",
            "trainerClass": "Class",
            "trainerPic": "Pic",
            "encounterMusic_gender": "Music",
            "aiFlags": "AI",
            "items": "Items",
            "doubleBattle": "Double Battle",
        }
        allowed = set(mapping)
        unknown = set(fields) - allowed
        if unknown:
            raise ProjectError(f"unsupported trainer fields: {', '.join(sorted(unknown))}")
        for fname, fval in fields.items():
            key = mapping[fname]
            if fname == "trainerName":
                if not re.fullmatch(r"[A-Za-z0-9 .'\-]{0,10}", fval or ""):
                    raise ProjectError("trainer name must be 0-10 plain characters")
                t.header[key] = fval
            elif fname == "doubleBattle":
                t.header[key] = "Yes" if str(fval).upper() == "TRUE" else "No"
            elif fname in ("aiFlags", "items"):
                prefix = "AI_FLAG_" if fname == "aiFlags" else "ITEM_"
                parts = [p.strip() for p in (fval or "").split(",") if p.strip()]
                t.header[key] = " / ".join(_display(prefix, p) for p in parts)
            else:
                prefix = {"trainerClass": "TRAINER_CLASS_",
                          "trainerPic": "TRAINER_PIC_",
                          "encounterMusic_gender": "TRAINER_ENCOUNTER_MUSIC_"}[fname]
                t.header[key] = _display(prefix, fval)
        self._write_trainer(t)
        return self.detail(const)

    def update_mon(self, const: str, index: int, fields: dict[str, str]) -> dict:
        t = self._trainer(const)
        if not 0 <= index < len(t.mons):
            raise ProjectError("no such party slot")
        mon = t.mons[index]
        self._apply_mon(mon, fields)
        self._write_trainer(t)
        return self.detail(const)

    def add_mon(self, const: str, mon: dict[str, str]) -> dict:
        t = self._trainer(const)
        if len(t.mons) >= MAX_PARTY:
            raise ProjectError(f"party is full ({MAX_PARTY} Pokémon max)")
        new = ExpPartyMon()
        self._apply_mon(new, mon)
        new.props.setdefault("Level", str(mon.get("lvl", 5)))
        t.mons.append(new)
        self._write_trainer(t)
        return self.detail(const)

    def remove_mon(self, const: str, index: int) -> dict:
        t = self._trainer(const)
        if not 0 <= index < len(t.mons):
            raise ProjectError("no such party slot")
        del t.mons[index]
        self._write_trainer(t)
        return self.detail(const)

    def _apply_mon(self, mon: ExpPartyMon, fields: dict[str, str]) -> None:
        if fields.get("species"):
            mon.species = self._species_const(fields["species"])
        if fields.get("heldItem") is not None:
            mon.item = self._item_const(fields["heldItem"])
        if fields.get("lvl") not in (None, ""):
            try:
                lvl = int(fields["lvl"])
            except ValueError:
                raise ProjectError("level must be an integer")
            if not 1 <= lvl <= 100:
                raise ProjectError("level must be 1..100")
            mon.props["Level"] = str(lvl)
        if fields.get("iv") not in (None, ""):
            try:
                iv = int(fields["iv"])
            except ValueError:
                raise ProjectError("iv must be an integer")
            if not 0 <= iv <= 31:
                raise ProjectError("iv must be 0..31")
            mon.props["IVs"] = " / ".join(f"{iv} {s}" for s in IV_STATS)
        if "moves" in fields:
            raw = fields.get("moves") or ""
            if isinstance(raw, str):
                raw = raw.strip().strip("{}")
                moves = [m.strip() for m in raw.split(",") if m.strip()]
            else:
                moves = list(raw)
            moves = [self._move_const(m) for m in moves if m not in ("", "MOVE_NONE")]
            if len(moves) > 4:
                raise ProjectError("at most four moves")
            for mv in moves:
                if mv not in self.constants.moves().names():
                    raise ProjectError(f"unknown move: {mv}")
            mon.moves = moves

    def _write_trainer(self, tr: ExpTrainer) -> None:
        lines = self.files[tr.rel]
        new_lines = self._render(tr)
        text = "".join(lines[:tr.start] + new_lines + lines[tr.end:])
        with self.project.backup_session(f"edit trainer {tr.const}"):
            self.project.write(tr.rel, text)
        self.reload()

    def _render(self, tr: ExpTrainer) -> list[str]:
        out = [f"=== {tr.const} ===\n"]
        for k, v in tr.header.items():
            out.append(f"{k}: {v}\n")
        out.append("\n")
        for mon in tr.mons:
            out.extend(self._render_mon(mon))
            out.append("\n")
        return out

    def _render_mon(self, mon: ExpPartyMon) -> list[str]:
        _by_name, by_const = _species_maps(self.project)
        name = by_const.get(mon.species) or _display("SPECIES_", mon.species)
        head = name
        if mon.nickname:
            head += f" ({mon.nickname})"
        if mon.gender:
            head += f" ({mon.gender})"
        if mon.item and mon.item != "ITEM_NONE":
            head += f" @ {_display('ITEM_', mon.item)}"
        out = [head + "\n"]
        for k, v in mon.props.items():
            out.append(f"{k}: {v}\n")
        for mv in mon.moves:
            out.append(f"- {_display('MOVE_', mv)}\n")
        return out
