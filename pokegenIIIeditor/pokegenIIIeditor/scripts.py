"""Script editor support: symbol index, script lists and safe insertion.

A "script list" is any table that holds script symbols or script commands:

- assembly pointer lists (``gBattleScriptsForMoveEffects::`` + ``.4byte``),
- C animation tables (``sAnimTable_*[] = { ANIMCMD_... }``),
- C struct lists with a script field (expansion ``gBattleMoveEffects``).

The editor can create a new labelled script and put it into a chosen slot.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import cparse
from .constants import Constants, parse_defines, parse_enums
from .project import Project, ProjectError

ASM_LABEL_RE = re.compile(r"(?m)^([A-Za-z_]\w*)::?[ \t]*(?:@.*)?$")
FOURBYTE_RE = re.compile(r"(?m)^[ \t]*\.4byte[ \t]+([A-Za-z_]\w*)")
ANIM_TABLE_RE = re.compile(r"const union AnimCmd \*const (\w+)\[\]\s*=\s*\{")
MACRO_RE = re.compile(r"(?m)^\s*\.macro\s+(\w+)")

MOVE_EFFECTS_H = "src/data/battle_move_effects.h"
BATTLE_SCRIPTS_S = "data/battle_scripts_1.s"

SCRIPT_GROUPS = ("Ability scripts", "Move effects", "Object effects",
                 "Battle scripts", "Field effects", "Contest scripts",
                 "Mystery event", "Other script lists")

VARIABLE_PREFIXES = (
    "VAR_", "FLAG_", "SPECIAL_", "LOCALID_", "MAP_", "TRAINER_",
    "OBJ_EVENT_", "BG_EVENT_", "COORD_EVENT_", "WARP_", "SONG_", "MUS_", "SE_",
)


@dataclass
class AsmEntry:
    index: int
    symbol: str
    start: int  # symbol span in the file
    end: int


@dataclass
class ScriptList:
    id: str
    label: str
    kind: str          # "asm" | "anim" | "struct"
    rel: str
    group: str
    start: int
    end: int
    entries: list = field(default_factory=list)
    keys: list = field(default_factory=list)
    field_name: Optional[str] = None


class ScriptModel:
    def __init__(self, project: Project, constants: Optional[Constants] = None):
        self.project = project
        self.constants = constants or Constants(project)
        self.reload()

    def reload(self) -> None:
        self._lists: dict[str, ScriptList] = {}
        self._labels: dict[str, tuple[str, int, int]] = {}
        self._symbols: Optional[dict] = None
        self._body_cache: dict[str, str] = {}
        self._scan_asm()
        self._scan_anim_tables()
        self._scan_move_effects()

    # ================================================================== files
    def _rel_files(self, base: str, suffixes: tuple[str, ...]) -> list[str]:
        root = self.project.root / base
        if not root.is_dir():
            return []
        out = []
        for p in sorted(root.rglob("*")):
            if not p.is_file() or p.suffix not in suffixes:
                continue
            rel = str(p.relative_to(self.project.root))
            if any(part in ("build", ".git", "tools") for part in p.parts):
                continue
            out.append(rel)
        return out

    def _asm_files(self) -> list[str]:
        files = self._rel_files("data", (".s", ".inc"))
        files += self._rel_files("asm", (".s", ".inc"))
        return files

    # ================================================================== scan
    def _scan_asm(self) -> None:
        for rel in self._asm_files():
            text = self.project.read(rel)
            labels = list(ASM_LABEL_RE.finditer(text))
            for i, m in enumerate(labels):
                label = m.group(1)
                body_start = m.end()
                body_end = labels[i + 1].start() if i + 1 < len(labels) else len(text)
                self._labels.setdefault(label, (rel, body_start, body_end))
                body = text[body_start:body_end]
                found = list(FOURBYTE_RE.finditer(body))
                if len(found) < 2:
                    continue
                entries = []
                for n, fm in enumerate(found):
                    entries.append(AsmEntry(n, fm.group(1),
                                            body_start + fm.start(1),
                                            body_start + fm.end(1)))
                lid = f"asm:{rel}:{label}"
                self._lists[lid] = ScriptList(
                    id=lid, label=label, kind="asm", rel=rel,
                    group=self._group_for(label, rel),
                    start=body_start, end=body_end, entries=entries)

    def _scan_anim_tables(self) -> None:
        for rel in self._rel_files("src/data", (".h",)):
            text = self.project.read(rel)
            if "sAnimTable_" not in text:
                continue
            for m in ANIM_TABLE_RE.finditer(text):
                brace = text.find("{", m.end() - 1)
                end = cparse.find_matching(text, brace)
                if end == -1:
                    continue
                label = m.group(1)
                lid = f"anim:{rel}:{label}"
                self._lists[lid] = ScriptList(
                    id=lid, label=label, kind="anim", rel=rel,
                    group="Object effects", start=brace + 1, end=end)

    def _scan_move_effects(self) -> None:
        if not self.project.exists(MOVE_EFFECTS_H):
            return
        text = self.project.read(MOVE_EFFECTS_H)
        try:
            start, end = cparse.find_table(text, "gBattleMoveEffects[")
        except ValueError:
            return
        keys = []
        for e in cparse.iter_designated_entries(text[start:end]):
            keys.append(e.key)
        if not keys:
            return
        lid = f"struct:{MOVE_EFFECTS_H}:gBattleMoveEffects"
        self._lists[lid] = ScriptList(
            id=lid, label="gBattleMoveEffects", kind="struct", rel=MOVE_EFFECTS_H,
            group="Move effects", start=start, end=end, keys=keys,
            field_name="battleScript")

    @staticmethod
    def _group_for(label: str, rel: str) -> str:
        s = (label + " " + rel).lower()
        if "abil" in s:
            return "Ability scripts"
        if "moveeffect" in s or "move_effect" in s:
            return "Move effects"
        if "object" in s or label.startswith(("sAnimTable", "gObject")):
            return "Object effects"
        if "battle_scripts" in s or label.lower().startswith("gbattle"):
            return "Battle scripts"
        if "field_effect" in s:
            return "Field effects"
        if "contest" in s:
            return "Contest scripts"
        if "mystery" in s:
            return "Mystery event"
        return "Other script lists"

    # ================================================================ symbols
    def symbols(self) -> dict:
        if self._symbols is not None:
            return self._symbols
        constants: set[str] = set()
        variables: set[str] = set()
        for rel in self._rel_files("include/constants", (".h",)):
            try:
                text = self.project.read(rel)
            except ProjectError:
                continue
            names = set(parse_defines(text))
            names |= set(parse_enums(text))
            for name in names:
                if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
                    continue
                (variables if name.startswith(VARIABLE_PREFIXES) else constants).add(name)
        commands: dict[str, set[str]] = {
            "commands": set(), "battle_commands": set(),
            "movement_commands": set(), "macros": set(),
        }
        for rel in self._rel_files("asm/macros", (".inc",)):
            text = self.project.read(rel)
            name = rel.rsplit("/", 1)[-1]
            bucket = ("battle_commands" if "battle" in name else
                      "movement_commands" if "movement" in name else
                      "commands" if name == "event.inc" else "macros")
            commands[bucket].update(MACRO_RE.findall(text))
        self._symbols = {
            "constants": sorted(constants),
            "variables": sorted(variables),
            "commands": sorted(commands["commands"]),
            "battle_commands": sorted(commands["battle_commands"]),
            "movement_commands": sorted(commands["movement_commands"]),
            "macros": sorted(commands["macros"]),
            "labels": sorted(self._labels),
        }
        return self._symbols

    # ================================================================== lists
    def lists(self) -> list[dict]:
        out = []
        for sl in self._lists.values():
            count = len(sl.entries) if sl.kind == "asm" else (
                len(sl.keys) if sl.kind == "struct" else self._anim_entry_count(sl))
            out.append({"id": sl.id, "label": sl.label, "kind": sl.kind,
                        "file": sl.rel, "group": sl.group, "count": count})
        out.sort(key=lambda x: (SCRIPT_GROUPS.index(x["group"])
                                if x["group"] in SCRIPT_GROUPS else 99,
                                x["label"]))
        return out

    def _anim_text(self, sl: ScriptList) -> str:
        return self.project.read(sl.rel)[sl.start:sl.end]

    def _anim_entries(self, sl: ScriptList) -> list[str]:
        return [p.strip() for p in cparse.split_top_level(self._anim_text(sl))
                if p.strip() and p.strip() != "ANIMCMD_END"]

    def _anim_entry_count(self, sl: ScriptList) -> int:
        return len(self._anim_entries(sl))

    def list_detail(self, list_id: str) -> dict:
        sl = self._list(list_id)
        if sl.kind == "asm":
            entries = [{"index": e.index, "value": e.symbol,
                        "body": self._label_body(e.symbol)} for e in sl.entries]
        elif sl.kind == "anim":
            entries = [{"index": i, "value": v} for i, v in enumerate(self._anim_entries(sl))]
        else:
            entries = []
            text = self.project.read(sl.rel)
            for i, e in enumerate(cparse.iter_designated_entries(text[sl.start:sl.end])):
                fields = cparse.parse_struct_fields(e.value)
                entries.append({"index": i, "value": e.key,
                                "field": fields.get(sl.field_name or "", "")})
        return {"id": sl.id, "label": sl.label, "kind": sl.kind, "file": sl.rel,
                "group": sl.group, "entries": entries}

    def _list(self, list_id: str) -> ScriptList:
        if list_id not in self._lists:
            raise ProjectError(f"unknown script list: {list_id}")
        return self._lists[list_id]

    def _label_body(self, symbol: str) -> Optional[str]:
        if symbol in self._body_cache:
            return self._body_cache[symbol]
        hit = self._labels.get(symbol)
        if not hit:
            return None
        rel, start, end = hit
        body = self.project.read(rel)[start:end]
        self._body_cache[symbol] = body
        return body

    # ================================================================= insert
    def insert(self, list_id: str, index: Optional[int], script: str,
               label: Optional[str] = None) -> dict:
        script = (script or "").strip("\n")
        if not script.strip():
            raise ProjectError("script is empty")
        sl = self._list(list_id)
        label, definition = self._normalise(script, label)
        with self.project.backup_session(f"insert script into {sl.label}"):
            if sl.kind == "asm":
                self._insert_asm(sl, index, label, definition)
            elif sl.kind == "anim":
                self._insert_anim(sl, script)
            else:
                self._insert_struct(sl, index, label, definition)
        self.reload()
        return self.list_detail(list_id)

    def _normalise(self, script: str, label: Optional[str]) -> tuple[str, str]:
        first = script.splitlines()[0].strip()
        m = re.match(r"^([A-Za-z_]\w*)::?$", first)
        if m:
            name = m.group(1)
            rest = "\n".join(script.splitlines()[1:]).rstrip()
            return name, (name + "::\n" + rest + ("\n" if rest else ""))
        name = (label or "").strip() or self._unique_label("Script_New")
        if name in self._labels:
            raise ProjectError(f"script label already exists: {name}")
        body = "\n".join(("    " + ln) if ln.strip() else "" for ln in script.splitlines())
        return name, f"{name}::\n{body}\n"

    def _unique_label(self, stem: str) -> str:
        n = 1
        while f"{stem}_{n}" in self._labels:
            n += 1
        return f"{stem}_{n}"

    def _insert_asm(self, sl: ScriptList, index: Optional[int],
                    label: str, definition: str) -> None:
        text = self.project.read(sl.rel)
        if index is not None and 0 <= index < len(sl.entries):
            e = sl.entries[index]
            text = text[:e.start] + label + text[e.end:]
        else:
            at = sl.end
            # Keep the new entry on its own line before the next label.
            prefix = "" if at == 0 or text[at - 1] == "\n" else "\n"
            text = text[:at] + prefix + f"    .4byte {label}\n" + text[at:]
        if not text.endswith("\n"):
            text += "\n"
        text += "\n" + definition
        self.project.write(sl.rel, text)

    def _insert_anim(self, sl: ScriptList, script: str) -> None:
        text = self.project.read(sl.rel)
        body_start, body_end = sl.start, sl.end
        body = text[body_start:body_end]
        m = re.search(r"\bANIMCMD_END\b", body)
        at = body_start + (m.start() if m else len(body))
        lines = "\n".join(("    " + ln) if ln.strip() else "" for ln in script.splitlines())
        prefix = "" if at == 0 or text[at - 1] == "\n" else "\n"
        text = text[:at] + prefix + lines + "\n" + text[at:]
        self.project.write(sl.rel, text)

    def _insert_struct(self, sl: ScriptList, index: Optional[int],
                       label: str, definition: str) -> None:
        if index is None or not 0 <= index < len(sl.keys):
            raise ProjectError("choose an entry to receive the script")
        asm_rel = BATTLE_SCRIPTS_S if self.project.exists(BATTLE_SCRIPTS_S) else None
        if asm_rel is None:
            raise ProjectError("no battle script file to hold the new script")
        text = self.project.read(sl.rel)
        body = text[sl.start:sl.end]
        entries = list(cparse.iter_designated_entries(body))
        e = entries[index]
        value = e.value
        value = cparse.set_or_insert_struct_field(value, sl.field_name or "battleScript", label)
        body = cparse.replace_span(body, e.start, e.end, value)
        text = text[:sl.start] + body + text[sl.end:]
        asm = self.project.read(asm_rel)
        if not asm.endswith("\n"):
            asm += "\n"
        asm += "\n" + definition
        self.project.write(sl.rel, text)
        self.project.write(asm_rel, asm)

    # ============================================================ script CRUD
    def script_info(self, label: str) -> dict:
        hit = self._labels.get(label)
        if not hit:
            raise ProjectError(f"unknown script: {label}")
        rel, start, end = hit
        body = self.project.read(rel)[start:end].strip("\n")
        return {"label": label, "file": rel, "body": body,
                "references": self.references(label)}

    def _c_source_files(self) -> list[str]:
        if not hasattr(self, "_c_files_cache"):
            files = []
            for base in ("src", "include"):
                files += self._rel_files(base, (".c", ".h"))
            self._c_files_cache = files
        return self._c_files_cache

    def references(self, label: str, scan_c: bool = False) -> list[dict]:
        refs: list[dict] = []
        for sl in self._lists.values():
            if sl.kind == "asm":
                for e in sl.entries:
                    if e.symbol == label:
                        refs.append({"kind": "list", "list": sl.id,
                                     "list_label": sl.label, "group": sl.group,
                                     "index": e.index})
            elif sl.kind == "struct":
                text = self.project.read(sl.rel)[sl.start:sl.end]
                for i, e in enumerate(cparse.iter_designated_entries(text)):
                    if re.search(rf"\b{re.escape(label)}\b", e.value):
                        refs.append({"kind": "list", "list": sl.id,
                                     "list_label": sl.label, "group": sl.group,
                                     "index": i})
        if scan_c:
            for rel in self._c_source_files():
                text = self.project.read(rel)
                if re.search(rf"\b{re.escape(label)}\b", text):
                    refs.append({"kind": "text", "file": rel})
        return refs

    def save_script(self, label: str, body: str) -> dict:
        hit = self._labels.get(label)
        if not hit:
            raise ProjectError(f"unknown script: {label}")
        rel, start, end = hit
        lines = body.strip("\n").splitlines()
        if lines and re.match(rf"^\s*{re.escape(label)}::?\s*$", lines[0]):
            lines = lines[1:]
        text = self.project.read(rel)
        new = "\n" + "\n".join(lines) + ("\n" if lines else "")
        with self.project.backup_session(f"edit script {label}"):
            self.project.write(rel, text[:start] + new + text[end:])
        self.reload()
        return self.script_info(label)

    def rename_script(self, label: str, new_label: str) -> dict:
        if label not in self._labels:
            raise ProjectError(f"unknown script: {label}")
        if not re.fullmatch(r"[A-Za-z_]\w*", new_label or ""):
            raise ProjectError("new label must be a C/asm identifier")
        if new_label in self._labels:
            raise ProjectError(f"label already exists: {new_label}")
        changed = []
        with self.project.backup_session(f"rename script {label} -> {new_label}"):
            for rel in self._asm_files() + self._c_source_files():
                text = self.project.read(rel)
                if not re.search(rf"\b{re.escape(label)}\b", text):
                    continue
                text = re.sub(rf"\b{re.escape(label)}\b", new_label, text)
                self.project.write(rel, text)
                changed.append(rel)
        if not changed:
            raise ProjectError(f"no references found for {label}")
        self.reload()
        return self.script_info(new_label)

    def duplicate_script(self, label: str, new_label: Optional[str] = None,
                         list_id: Optional[str] = None,
                         index: Optional[int] = None) -> dict:
        hit = self._labels.get(label)
        if not hit:
            raise ProjectError(f"unknown script: {label}")
        new_label = (new_label or "").strip() or self._unique_label(label + "_Copy")
        if not re.fullmatch(r"[A-Za-z_]\w*", new_label):
            raise ProjectError("new label must be a C/asm identifier")
        if new_label in self._labels:
            raise ProjectError(f"label already exists: {new_label}")
        rel, start, end = hit
        text = self.project.read(rel)
        body = text[start:end].strip("\n")
        definition = f"{new_label}::\n{body}\n"
        if not text.endswith("\n"):
            text += "\n"
        text += "\n" + definition
        with self.project.backup_session(f"duplicate script {label} -> {new_label}"):
            self.project.write(rel, text)
        self.reload()
        if list_id:
            self.assign(list_id, index, new_label)
        return self.script_info(new_label)

    def delete_script(self, label: str) -> dict:
        hit = self._labels.get(label)
        if not hit:
            raise ProjectError(f"unknown script: {label}")
        refs = self.references(label, scan_c=True)
        c_refs = [r for r in refs if r["kind"] == "text"]
        if c_refs:
            raise ProjectError(
                "script is referenced from C code; remove those references first: "
                + ", ".join(r["file"] for r in c_refs[:5]))
        rel, start, end = hit
        fallback = ("BattleScript_ButItFailed" if "BattleScript_ButItFailed" in self._labels
                    else "BattleScript_MoveEnd" if "BattleScript_MoveEnd" in self._labels
                    else None)
        edits: dict[str, list[tuple[int, int, str]]] = {}
        for ref in refs:
            if ref["kind"] != "list":
                continue
            sl = self._list(ref["list"])
            if sl.kind == "asm":
                e = sl.entries[ref["index"]]
                local = fallback or next(
                    (x.symbol for x in sl.entries if x.symbol != label), None)
                if not local:
                    raise ProjectError("no fallback script available for list reference")
                edits.setdefault(sl.rel, []).append((e.start, e.end, local))
            elif sl.kind == "struct":
                text = self.project.read(sl.rel)[sl.start:sl.end]
                entries = list(cparse.iter_designated_entries(text))
                e = entries[ref["index"]]
                local = fallback
                if not local:
                    for other in entries:
                        val = cparse.parse_struct_fields(other.value).get(
                            sl.field_name or "battleScript", "")
                        if val and val != label:
                            local = val
                            break
                if not local:
                    raise ProjectError("no fallback script available for struct reference")
                value = cparse.set_or_insert_struct_field(
                    e.value, sl.field_name or "battleScript", local)
                edits.setdefault(sl.rel, []).append(
                    (sl.start + e.start, sl.start + e.end, value))
        line_start = self.project.read(rel).rfind("\n", 0, start) + 1
        edits.setdefault(rel, []).append((line_start, end, ""))
        with self.project.backup_session(f"delete script {label}"):
            for frel, spans in edits.items():
                text = self.project.read(frel)
                for s, e, new in sorted(spans, reverse=True):
                    text = text[:s] + new + text[e:]
                self.project.write(frel, text)
        self.reload()
        return {"deleted": label, "replaced_references": len(refs) - len(c_refs)}

    def assign(self, list_id: str, index: Optional[int], label: str) -> dict:
        if label not in self._labels:
            raise ProjectError(f"unknown script: {label}")
        sl = self._list(list_id)
        if sl.kind == "anim":
            raise ProjectError("cannot assign a script label to an animation table")
        if sl.kind == "asm":
            text = self.project.read(sl.rel)
            if index is not None and 0 <= index < len(sl.entries):
                e = sl.entries[index]
                text = text[:e.start] + label + text[e.end:]
            else:
                at = sl.end
                prefix = "" if at == 0 or text[at - 1] == "\n" else "\n"
                text = text[:at] + prefix + f"    .4byte {label}\n" + text[at:]
            with self.project.backup_session(f"assign script to {sl.label}"):
                self.project.write(sl.rel, text)
        else:
            if index is None or not 0 <= index < len(sl.keys):
                raise ProjectError("choose an entry to receive the script")
            text = self.project.read(sl.rel)
            body = text[sl.start:sl.end]
            entries = list(cparse.iter_designated_entries(body))
            e = entries[index]
            value = cparse.set_or_insert_struct_field(
                e.value, sl.field_name or "battleScript", label)
            body = cparse.replace_span(body, e.start, e.end, value)
            with self.project.backup_session(f"assign script to {sl.label}"):
                self.project.write(sl.rel, text[:sl.start] + body + text[sl.end:])
        self.reload()
        return self.list_detail(list_id)

    # ======================================================= ability scripts
    def ability_scripts(self, ability: str,
                        extra_labels: Optional[list[str]] = None) -> dict:
        if not hasattr(self, "_ability_cache"):
            self._ability_cache: dict[str, list[str]] = {}
            self._ability_c_refs: dict[str, dict] = {}
            self._c_texts: dict[str, str] = {}
        if ability in self._ability_cache:
            labels = self._ability_cache[ability]
            c_refs = self._ability_c_refs.get(ability, {})
        else:
            labels: set[str] = set()
            c_refs: dict[str, list[dict]] = {}
            suffix = ability[len("ABILITY_"):] if ability.startswith("ABILITY_") else ability
            camel = "".join(p.capitalize() for p in suffix.split("_") if p)
            if len(camel) >= 3:
                for lab in self._labels:
                    rest = lab[len("BattleScript_"):] if lab.startswith("BattleScript_") else lab
                    if rest.lower().startswith(camel.lower()):
                        labels.add(lab)
            for rel in self._c_source_files():
                if not rel.endswith(".c"):
                    continue
                if rel not in self._c_texts:
                    self._c_texts[rel] = self.project.read(rel)
                text = self._c_texts[rel]
                for m in re.finditer(rf"\b{re.escape(ability)}\b", text):
                    base = max(0, m.start() - 500)
                    window = text[base:m.end() + 500]
                    for sm in re.finditer(r"\bBattleScript_\w+", window):
                        lab = sm.group(0)
                        s, e = base + sm.start(), base + sm.end()
                        refs = c_refs.setdefault(lab, [])
                        if all(r["start"] != s for r in refs):
                            refs.append({"file": rel, "start": s, "end": e,
                                         "line": text.count("\n", 0, s) + 1})
                    labels.update(re.findall(r"\bBattleScript_\w+", window))
            labels = {lab for lab in labels if lab in self._labels}
            self._ability_cache[ability] = sorted(labels)
            self._ability_c_refs[ability] = c_refs
            labels = self._ability_cache[ability]
        all_labels = set(labels)
        for extra in extra_labels or []:
            if extra in self._labels:
                all_labels.add(extra)
        scripts = []
        for lab in sorted(all_labels):
            info = self.script_info(lab)
            info["c_references"] = sorted(
                c_refs.get(lab, []), key=lambda r: (r["file"], r["start"]))
            scripts.append(info)
        return {"ability": ability, "scripts": scripts, "lists": self.lists()}

    def replace_reference(self, rel: str, start: int, end: int,
                          old: str, new: str) -> dict:
        if new not in self._labels:
            raise ProjectError(f"unknown script: {new}")
        text = self.project.read(rel)
        if text[start:end] != old:
            raise ProjectError("the C reference changed on disk; reload the ability")
        with self.project.backup_session(f"replace script reference {old} -> {new}"):
            self.project.write(rel, text[:start] + new + text[end:])
        self.reload()
        return {"file": rel, "old": old, "new": new}

