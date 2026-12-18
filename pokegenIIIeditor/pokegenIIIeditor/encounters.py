"""Wild encounter editing (src/data/wild_encounters.json).

Edits are applied to the JSON *text* so the checked-in formatting survives;
the result is re-parsed before it is written.
"""

from __future__ import annotations

import json
import re
from typing import Optional

from .constants import Constants
from .project import Project, ProjectError

ENCOUNTERS_JSON = "src/data/wild_encounters.json"
MON_TYPES = ("land_mons", "water_mons", "rock_smash_mons", "fishing_mons")


class EncounterModel:
    def __init__(self, project: Project, constants: Optional[Constants] = None):
        self.project = project
        self.constants = constants or Constants(project)
        self.reload()

    def reload(self) -> None:
        self.text = self.project.read(ENCOUNTERS_JSON)
        try:
            self.data = json.loads(self.text)
        except json.JSONDecodeError as exc:
            raise ProjectError(f"invalid wild_encounters.json: {exc}") from exc

    @property
    def groups(self) -> list[dict]:
        return self.data.get("wild_encounter_groups", [])

    # ------------------------------------------------------------------ read
    def list_groups(self) -> list[dict]:
        out = []
        for gi, grp in enumerate(self.groups):
            rates = {}
            for f in grp.get("fields", []):
                rates[f.get("type")] = f.get("encounter_rates", [])
            encounters = []
            for ei, enc in enumerate(grp.get("encounters", [])):
                types = [t for t in MON_TYPES if t in enc]
                encounters.append({
                    "index": ei,
                    "map": enc.get("map", enc.get("base_label", f"#{ei}")),
                    "base_label": enc.get("base_label", ""),
                    "types": types,
                })
            out.append({
                "index": gi,
                "label": grp.get("label", f"group {gi}"),
                "for_maps": bool(grp.get("for_maps")),
                "rates": rates,
                "encounters": encounters,
            })
        return out

    def encounter(self, gi: int, ei: int) -> dict:
        grp, enc = self._enc(gi, ei)
        rates = {f.get("type"): f.get("encounter_rates", []) for f in grp.get("fields", [])}
        out = {
            "group": gi,
            "index": ei,
            "map": enc.get("map", ""),
            "base_label": enc.get("base_label", ""),
            "sections": [],
        }
        for mtype in MON_TYPES:
            if mtype not in enc:
                continue
            section = enc[mtype]
            out["sections"].append({
                "type": mtype,
                "encounter_rate": section.get("encounter_rate", 0),
                "max_slots": len(rates.get(mtype, [])) or len(section.get("mons", [])),
                "mons": section.get("mons", []),
            })
        return out

    # ------------------------------------------------------------------ edit
    def update_slot(self, gi: int, ei: int, mtype: str, slot: int,
                    species: Optional[str] = None,
                    min_level: Optional[int] = None,
                    max_level: Optional[int] = None) -> dict:
        _grp, enc = self._enc(gi, ei)
        section = self._section(enc, mtype)
        mons = section.setdefault("mons", [])
        if not 0 <= slot < len(mons):
            raise ProjectError("slot out of range")
        mon = mons[slot]
        changes = []
        base = ("wild_encounter_groups", gi, "encounters", ei, mtype, "mons", slot)
        if species is not None:
            self._check_species(species)
            changes.append((base + ("species",), species))
        if min_level is not None:
            changes.append((base + ("min_level",), self._check_level(min_level)))
        if max_level is not None:
            changes.append((base + ("max_level",), self._check_level(max_level)))
        if not changes:
            return self.encounter(gi, ei)
        vals = {p[-1]: v for p, v in changes}
        new_min = vals.get("min_level", mon.get("min_level", 1))
        new_max = vals.get("max_level", mon.get("max_level", 1))
        if new_min > new_max:
            raise ProjectError("min_level cannot be greater than max_level")
        self._replace_values(changes)
        self._commit()
        return self.encounter(gi, ei)

    def add_slot(self, gi: int, ei: int, mtype: str, species: str,
                 min_level: int, max_level: int, slot: Optional[int] = None) -> dict:
        grp, enc = self._enc(gi, ei)
        self._check_species(species)
        min_level = self._check_level(min_level)
        max_level = self._check_level(max_level)
        if min_level > max_level:
            raise ProjectError("min_level cannot be greater than max_level")
        section = self._section(enc, mtype)
        mons = section.setdefault("mons", [])
        if slot is not None and 0 <= slot < len(mons):
            return self.update_slot(gi, ei, mtype, slot, species, min_level, max_level)
        max_slots = len(self._rates(grp, mtype)) or len(mons) + 1
        if len(mons) >= max_slots:
            raise ProjectError(
                f"all {max_slots} encounter slots are full; choose a slot to replace")
        self._append_mon(gi, ei, mtype, species, min_level, max_level)
        self._commit()
        return self.encounter(gi, ei)

    def set_rate(self, gi: int, ei: int, mtype: str, rate: int) -> dict:
        _grp, enc = self._enc(gi, ei)
        self._section(enc, mtype)
        try:
            rate = int(rate)
        except (TypeError, ValueError):
            raise ProjectError("encounter rate must be an integer")
        if not 0 <= rate <= 100:
            raise ProjectError("encounter rate must be 0..100")
        self._replace_values([(
            ("wild_encounter_groups", gi, "encounters", ei, mtype, "encounter_rate"), rate)])
        self._commit()
        return self.encounter(gi, ei)

    # --------------------------------------------------------------- helpers
    def _enc(self, gi: int, ei: int) -> tuple[dict, dict]:
        try:
            grp = self.groups[gi]
            enc = grp["encounters"][ei]
        except (IndexError, KeyError):
            raise ProjectError("unknown encounter group/index")
        return grp, enc

    @staticmethod
    def _section(enc: dict, mtype: str) -> dict:
        if mtype not in MON_TYPES:
            raise ProjectError(f"unknown encounter type: {mtype}")
        if mtype not in enc:
            raise ProjectError(f"encounter has no {mtype}")
        return enc[mtype]

    @staticmethod
    def _rates(grp: dict, mtype: str) -> list:
        for f in grp.get("fields", []):
            if f.get("type") == mtype:
                return f.get("encounter_rates", [])
        return []

    def _check_species(self, species: str) -> None:
        if species not in self.constants.species().names():
            raise ProjectError(f"unknown species: {species}")

    @staticmethod
    def _check_level(level) -> int:
        try:
            level = int(level)
        except (TypeError, ValueError):
            raise ProjectError("level must be an integer")
        if not 1 <= level <= 100:
            raise ProjectError("level must be 1..100")
        return level

    def _replace_values(self, changes: list[tuple[tuple, object]]) -> None:
        spans = _json_spans(self.text)
        edits = []
        for path, value in changes:
            if path not in spans:
                raise ProjectError(f"could not locate {'.'.join(map(str, path))} in JSON")
            s, e = spans[path]
            edits.append((s, e, json.dumps(value)))
        for s, e, new in sorted(edits, reverse=True):
            self.text = self.text[:s] + new + self.text[e:]

    def _append_mon(self, gi: int, ei: int, mtype: str,
                    species: str, min_level: int, max_level: int) -> None:
        spans = _json_spans(self.text)
        arr_path = ("wild_encounter_groups", gi, "encounters", ei, mtype, "mons")
        if arr_path not in spans:
            raise ProjectError("could not locate encounter slot list in JSON")
        arr_start, arr_end = spans[arr_path]
        mons = self.groups[gi]["encounters"][ei][mtype]["mons"]
        line_start = self.text.rfind("\n", 0, arr_start) + 1
        arr_indent = self.text[line_start:arr_start]
        elem_indent = arr_indent + "  "
        if mons:
            last_path = arr_path + (len(mons) - 1,)
            el_start, el_end = spans[last_path]
            els_line = self.text.rfind("\n", 0, el_start) + 1
            elem_indent = self.text[els_line:el_start]
            raw = self.text[el_start:el_end]
            raw = _set_json_field(raw, "species", species)
            raw = _set_json_field(raw, "min_level", min_level)
            raw = _set_json_field(raw, "max_level", max_level)
            after = el_end
            while after < len(self.text) and self.text[after] in " \t\r\n":
                after += 1
            if after < len(self.text) and self.text[after] == ",":
                insert_at = after + 1
                insert = "\n" + elem_indent + raw
            else:
                insert_at = el_end
                insert = ",\n" + elem_indent + raw
        else:
            insert_at = arr_start + 1
            raw = _format_mon(elem_indent, species, min_level, max_level)
            insert = "\n" + raw + "\n" + arr_indent
        self.text = self.text[:insert_at] + insert + self.text[insert_at:]

    def _commit(self) -> None:
        try:
            self.data = json.loads(self.text)
        except json.JSONDecodeError as exc:
            # Never leave a broken data file behind.
            self.reload()
            raise ProjectError(f"edit produced invalid JSON: {exc}")
        with self.project.backup_session("wild encounters"):
            self.project.write(ENCOUNTERS_JSON, self.text)


# ---------------------------------------------------------------------------
# JSON text helpers
# ---------------------------------------------------------------------------

def _skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    return i


def _skip_string(text: str, i: int) -> int:
    assert text[i] == '"'
    i += 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == '"':
            return i + 1
        else:
            i += 1
    return i


def _json_spans(text: str) -> dict[tuple, tuple[int, int]]:
    out: dict[tuple, tuple[int, int]] = {}

    def scan(i: int, path: tuple) -> int:
        i = _skip_ws(text, i)
        start = i
        c = text[i]
        if c == "{":
            i += 1
            while True:
                i = _skip_ws(text, i)
                if text[i] == "}":
                    i += 1
                    break
                key_end = _skip_string(text, i)
                key = json.loads(text[i:key_end])
                i = _skip_ws(text, key_end)
                i += 1  # ':'
                i = scan(i, path + (key,))
                i = _skip_ws(text, i)
                if text[i] == ",":
                    i += 1
        elif c == "[":
            i += 1
            idx = 0
            while True:
                i = _skip_ws(text, i)
                if text[i] == "]":
                    i += 1
                    break
                i = scan(i, path + (idx,))
                idx += 1
                i = _skip_ws(text, i)
                if text[i] == ",":
                    i += 1
        elif c == '"':
            i = _skip_string(text, i)
        else:
            while i < len(text) and text[i] not in ",]} \t\r\n":
                i += 1
        out[path] = (start, i)
        return i

    scan(0, ())
    return out


def _set_json_field(raw: str, key: str, value) -> str:
    m = re.search(rf'("{key}"\s*:\s*)([^,\n}}]+)', raw)
    if not m:
        return raw
    old = m.group(2)
    trailing = old[len(old.rstrip()):]
    return raw[:m.start(2)] + json.dumps(value) + trailing + raw[m.end(2):]


def _format_mon(indent: str, species: str, min_level: int, max_level: int) -> str:
    inner = indent + "  "
    return (indent + "{\n"
            + f'{inner}"min_level": {min_level},\n'
            + f'{inner}"max_level": {max_level},\n'
            + f'{inner}"species": {json.dumps(species)}\n'
            + indent + "}")
