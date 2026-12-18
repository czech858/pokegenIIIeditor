"""Item data parsing helpers (used by the item creator and its UI prefill)."""

from __future__ import annotations

import re
from typing import Optional

from . import cparse
from .constants import Constants
from .project import Project, ProjectError

ITEM_DATA_H = "src/data/items.h"
ITEM_ICON_H = "src/data/item_icon_table.h"
ITEM_EFFECTS_H = "src/data/pokemon/item_effects.h"


def _table_entry(project: Project, rel: str, marker: str, key: str) -> Optional[str]:
    text = project.read(rel)
    start, end = cparse.find_table(text, marker)
    for e in cparse.iter_table_entries(text[start:end]):
        if e.key == key:
            return e.value.strip()
    return None


def get_item_detail(project: Project, constants: Constants, const: str) -> dict:
    if getattr(project, "profile", "master") == "expansion":
        from .expansion_moves import get_item_detail as _expansion
        return _expansion(project, constants, const)
    if const not in constants.items().names():
        raise ProjectError(f"unknown item: {const}")
    value = _table_entry(project, ITEM_DATA_H, "gItems[]", const) or "{}"
    fields = cparse.parse_struct_fields(value)
    name = const.replace("ITEM_", "")
    m = re.search(r'_\(\s*"(.*)"\s*\)', fields.get("name", ""), re.S)
    if m:
        name = m.group(1)

    icon = ["gItemIcon_QuestionMark", "gItemIconPalette_QuestionMark"]
    ival = _table_entry(project, ITEM_ICON_H, "gItemIconTable[ITEMS_COUNT + 1][2]", const)
    if ival:
        vals = [x.strip() for x in cparse.split_top_level(ival.strip().strip("{}"))]
        if len(vals) >= 2:
            icon = vals[:2]

    effect = _table_entry(project, ITEM_EFFECTS_H, "gItemEffectTable[]",
                          f"{const} - ITEM_POTION")
    desc_sym = fields.get("description", "").strip()
    desc_text = ""
    if desc_sym:
        text = project.read(ITEM_DATA_H)
        dm = re.search(rf"\b{re.escape(desc_sym)}\s*\[\]\s*=\s*_\(", text)
        if dm:
            end = text.find(");", dm.end())
            raw = text[dm.end():end if end != -1 else len(text)]
            desc_text = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', raw))
    return {
        "const": const,
        "name": name,
        "fields": fields,
        "icon": icon,
        "effect": effect or "NULL",
        "description_text": desc_text,
    }
