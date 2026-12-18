"""Map, route and object-event editing (data/maps/*/map.json and friends)."""

from __future__ import annotations

import json
import re
from typing import Optional

from . import cparse
from .constants import Constants
from .encounters import _json_spans, _set_json_field
from .project import Project, ProjectError

MAP_GROUPS_JSON = "data/maps/map_groups.json"
LAYOUTS_JSON = "data/layouts/layouts.json"
EVENT_OBJECTS_H = "include/constants/event_objects.h"

OBJECT_FIELDS = [
    "graphics_id", "x", "y", "elevation", "movement_type", "movement_range_x",
    "movement_range_y", "trainer_type", "trainer_sight_or_berry_tree_id",
    "script", "flag",
]
META_FIELDS = [
    "name", "music", "region_map_section", "weather", "map_type", "region",
    "allow_cycling", "allow_escaping", "allow_running", "show_map_name",
    "battle_scene", "floor_number",
]


def _map_rel(directory: str) -> str:
    return f"data/maps/{directory}/map.json"


class MapModel:
    def __init__(self, project: Project, constants: Optional[Constants] = None):
        self.project = project
        self.constants = constants or Constants(project)
        self._list_cache: Optional[list[dict]] = None
        self._gfx_cache: Optional[list[dict]] = None

    # ------------------------------------------------------------------ read
    def _groups(self) -> list[dict]:
        data = json.loads(self.project.read(MAP_GROUPS_JSON))
        order = data.get("group_order") or [k for k in data if k.startswith("gMapGroup_")]
        groups = []
        for name in order:
            dirs = data.get(name) or []
            groups.append({"name": name, "maps": dirs})
        return groups

    def list_maps(self) -> list[dict]:
        if self._list_cache is not None:
            return self._list_cache
        out = []
        for group in self._groups():
            for d in group["maps"]:
                rel = _map_rel(d)
                if not self.project.exists(rel):
                    continue
                try:
                    info = json.loads(self.project.read(rel))
                except (json.JSONDecodeError, ProjectError):
                    continue
                mtype = info.get("map_type", "")
                name = info.get("name", d)
                route = (mtype in ("MAP_TYPE_ROUTE", "MAP_TYPE_OCEAN_ROUTE")
                         or name.lower().startswith("route"))
                out.append({
                    "dir": d,
                    "id": info.get("id", ""),
                    "name": name,
                    "group": group["name"],
                    "map_type": mtype,
                    "region": info.get("region", ""),
                    "layout": info.get("layout", ""),
                    "is_route": route,
                    "objects": len(info.get("object_events") or []),
                })
        self._list_cache = out
        return out

    def routes(self) -> list[dict]:
        return [m for m in self.list_maps() if m["is_route"]]

    def detail(self, directory: str) -> dict:
        rel = _map_rel(directory)
        if not self.project.exists(rel):
            raise ProjectError(f"unknown map: {directory}")
        text = self.project.read(rel)
        data = json.loads(text)
        layout = self._layout(data.get("layout"))
        return {
            "dir": directory,
            "id": data.get("id", ""),
            "name": data.get("name", directory),
            "map_type": data.get("map_type", ""),
            "region": data.get("region", ""),
            "is_route": (data.get("map_type") in ("MAP_TYPE_ROUTE", "MAP_TYPE_OCEAN_ROUTE")
                         or data.get("name", "").lower().startswith("route")),
            "meta": {k: data.get(k) for k in META_FIELDS if k in data},
            "layout": layout,
            "connections": data.get("connections") or [],
            "object_events": data.get("object_events") or [],
            "warp_events": data.get("warp_events") or [],
            "coord_events": data.get("coord_events") or [],
            "bg_events": data.get("bg_events") or [],
            "object_fields": OBJECT_FIELDS,
            "object_graphics": self.object_graphics(),
            "movement_types": self._constants_group("include/constants/event_object_movement.h",
                                                    "MOVEMENT_TYPE_"),
            "trainer_types": self._constants_group("include/constants/trainers.h",
                                                   "TRAINER_TYPE_"),
            "elevations": self._constants_group("include/constants/event_object_movement.h",
                                                "ELEVATION_"),
        }

    def _layout(self, layout_id: Optional[str]) -> dict:
        if not layout_id:
            return {}
        try:
            data = json.loads(self.project.read(LAYOUTS_JSON))
        except (ProjectError, json.JSONDecodeError):
            return {}
        for lay in data.get("layouts", []):
            if lay.get("id") == layout_id:
                return lay
        return {}

    def _constants_group(self, rel: str, prefix: str) -> list[str]:
        try:
            raw = self.constants._load_raw(rel)  # noqa: SLF001
        except Exception:
            return []
        return sorted(n for n in raw if n.startswith(prefix))

    def object_graphics(self) -> list[dict]:
        if self._gfx_cache is not None:
            return self._gfx_cache
        raw = self._constants_group(EVENT_OBJECTS_H, "OBJ_EVENT_GFX_")
        self._gfx_cache = [{"name": n, "label": n[len("OBJ_EVENT_GFX_"):].replace("_", " ").title()}
                           for n in raw]
        return self._gfx_cache

    def object_assets(self, gfx: str) -> dict:
        """Resolve an OBJ_EVENT_GFX_* to its graphics info and raw asset paths."""
        root = self.project
        pointers = "src/data/object_events/object_event_graphics_info_pointers.h"
        info_h = "src/data/object_events/object_event_graphics_info.h"
        pics_h = "src/data/object_events/object_event_pic_tables.h"
        gfx_h = "src/data/object_events/object_event_graphics.h"
        movement_c = "src/event_object_movement.c"
        out: dict = {"gfx": gfx, "graphics_info": None, "images": [], "palette": []}
        try:
            ptr = root.read(pointers)
        except ProjectError:
            return out
        m = re.search(rf"\[{re.escape(gfx)}\]\s*=\s*&(gObjectEventGraphicsInfo_\w+)", ptr)
        if not m:
            return out
        sym = m.group(1)
        out["graphics_info"] = sym
        info_text = root.read(info_h)
        im = re.search(rf"const struct ObjectEventGraphicsInfo {re.escape(sym)}\s*=\s*\{{", info_text)
        fields = {}
        if im:
            end = cparse.find_matching(info_text, im.end() - 1)
            fields = cparse.parse_struct_fields("{" + info_text[im.end():end] + "}")
        pic_sym = fields.get("images", "").strip()
        pal_tag = fields.get("paletteTag", "").strip()
        if pic_sym:
            try:
                pic_text = root.read(pics_h)
                pm = re.search(rf"{re.escape(pic_sym)}\s*\[\]\s*=\s*\{{", pic_text)
                if pm:
                    pend = cparse.find_matching(pic_text, pm.end() - 1)
                    body = pic_text[pm.end():pend]
                    pic_syms = re.findall(r"\b(gObjectEventPic_\w+)", body)
                    gfx_text = root.read(gfx_h)
                    for ps in pic_syms:
                        gm = re.search(rf"{re.escape(ps)}\s*\[\]\s*=\s*\w+\s*\(([^)]*)\)", gfx_text)
                        if gm:
                            out["images"].extend(
                                p for p in re.findall(r'"([^"]+)"', gm.group(1))
                                if p.startswith("graphics/"))
            except ProjectError:
                pass
        if pal_tag:
            try:
                mov = root.read(movement_c)
                pm = re.search(rf"\{{\s*(gObjectEventPal_\w+)\s*,\s*{re.escape(pal_tag)}\s*\}}", mov)
                if pm:
                    pal_sym = pm.group(1)
                    gfx_text = root.read(gfx_h)
                    gm = re.search(rf"{re.escape(pal_sym)}\s*\[\]\s*=\s*\w+\s*\(([^)]*)\)", gfx_text)
                    if gm:
                        out["palette"] = [p for p in re.findall(r'"([^"]+)"', gm.group(1))
                                          if p.startswith("graphics/")]
                    out["palette_symbol"] = pal_sym
            except ProjectError:
                pass
        out["palette_tag"] = pal_tag
        return out

    # ------------------------------------------------------------------ edit
    def action(self, directory: str, payload: dict) -> dict:
        rel = _map_rel(directory)
        if not self.project.exists(rel):
            raise ProjectError(f"unknown map: {directory}")
        text = self.project.read(rel)
        data = json.loads(text)
        action = payload.get("action", "object")
        if action == "meta":
            text = self._update_meta(text, data, payload.get("fields") or {})
        elif action == "object":
            text = self._update_indexed(text, data, "object_events", int(payload.get("index", -1)),
                                        payload.get("fields") or {}, OBJECT_FIELDS)
        elif action == "add_object":
            text = self._append_element(text, data, "object_events",
                                        self._object_defaults(payload.get("fields") or {}))
        elif action == "remove_object":
            text = self._remove_element(text, data, "object_events", int(payload.get("index", -1)))
        elif action == "connection":
            text = self._update_indexed(text, data, "connections", int(payload.get("index", -1)),
                                        payload.get("fields") or {}, None)
        elif action == "add_connection":
            text = self._append_element(text, data, "connections",
                                        payload.get("fields") or {"map": "", "offset": 0,
                                                                  "direction": "CONNECTION_SOUTH"})
        elif action == "remove_connection":
            text = self._remove_element(text, data, "connections", int(payload.get("index", -1)))
        else:
            raise ProjectError(f"unknown map action: {action}")
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProjectError(f"edit produced invalid JSON: {exc}")
        with self.project.backup_session(f"edit map {directory}"):
            self.project.write(rel, text)
        self._list_cache = None
        return self.detail(directory)

    def _update_meta(self, text: str, data: dict, fields: dict) -> str:
        allowed = [k for k in META_FIELDS if k in data]
        unknown = set(fields) - set(allowed)
        if unknown:
            raise ProjectError(f"unsupported map fields: {', '.join(sorted(unknown))}")
        spans = _json_spans(text)
        edits = []
        for key, value in fields.items():
            if (key,) not in spans:
                continue
            s, e = spans[(key,)]
            edits.append((s, e, json.dumps(value)))
        for s, e, new in sorted(edits, reverse=True):
            text = text[:s] + new + text[e:]
        return text

    def _object_defaults(self, fields: dict) -> dict:
        out = {
            "graphics_id": "OBJ_EVENT_GFX_MAN_1",
            "x": 0, "y": 0, "elevation": 3,
            "movement_type": "MOVEMENT_TYPE_FACE_DOWN",
            "movement_range_x": 0, "movement_range_y": 0,
            "trainer_type": "TRAINER_TYPE_NONE",
            "trainer_sight_or_berry_tree_id": "0",
            "script": "0x0", "flag": "0",
        }
        for k, v in fields.items():
            if k in OBJECT_FIELDS:
                out[k] = v
        for k in ("x", "y", "elevation", "movement_range_x", "movement_range_y"):
            try:
                out[k] = int(out[k])
            except (TypeError, ValueError):
                out[k] = 0
        return out

    def _update_indexed(self, text: str, data: dict, key: str, index: int,
                        fields: dict, allowed: Optional[list[str]]) -> str:
        items = data.get(key) or []
        if not 0 <= index < len(items):
            raise ProjectError(f"{key} index out of range")
        item = items[index]
        if allowed is not None:
            unknown = set(fields) - set(allowed)
            if unknown:
                raise ProjectError(f"unsupported fields: {', '.join(sorted(unknown))}")
        else:
            unknown = set(fields) - set(item)
            if unknown:
                raise ProjectError(f"unsupported fields: {', '.join(sorted(unknown))}")
        spans = _json_spans(text)
        edits = []
        for fname, value in fields.items():
            path = (key, index, fname)
            if path not in spans:
                raise ProjectError(f"could not locate {'.'.join(map(str, path))}")
            s, e = spans[path]
            if fname in ("x", "y", "elevation", "movement_range_x", "movement_range_y"):
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    raise ProjectError(f"{fname} must be an integer")
            edits.append((s, e, json.dumps(value)))
        for s, e, new in sorted(edits, reverse=True):
            text = text[:s] + new + text[e:]
        return text

    def _append_element(self, text: str, data: dict, key: str, element: dict) -> str:
        spans = _json_spans(text)
        if (key,) not in spans:
            raise ProjectError(f"map has no {key} list")
        arr_start, _arr_end = spans[(key,)]
        items = data.get(key) or []
        line_start = text.rfind("\n", 0, arr_start) + 1
        arr_indent = text[line_start:arr_start]
        elem_indent = arr_indent + "  "
        raw = _format_json_element(element, elem_indent)
        if items:
            last = spans[(key, len(items) - 1)]
            el_start = last[0]
            els_line = text.rfind("\n", 0, el_start) + 1
            elem_indent = text[els_line:el_start]
            raw = _format_json_element(element, elem_indent)
            after = last[1]
            while after < len(text) and text[after] in " \t\r\n":
                after += 1
            if after < len(text) and text[after] == ",":
                insert_at = after + 1
                insert = "\n" + raw
            else:
                insert_at = last[1]
                insert = ",\n" + raw
        else:
            insert_at = arr_start + 1
            insert = "\n" + raw + "\n" + arr_indent
        return text[:insert_at] + insert + text[insert_at:]

    def _remove_element(self, text: str, data: dict, key: str, index: int) -> str:
        items = data.get(key) or []
        if not 0 <= index < len(items):
            raise ProjectError(f"{key} index out of range")
        spans = _json_spans(text)
        s, e = spans[(key, index)]
        after = e
        while after < len(text) and text[after] in " \t\r\n":
            after += 1
        if after < len(text) and text[after] == ",":
            after += 1
            line_start = text.rfind("\n", 0, s) + 1
            if text[line_start:s].strip():
                line_start = s
            return text[:line_start] + text[after:]
        before = text.rfind(",", 0, s)
        if before != -1:
            return text[:before] + text[after:]
        return text[:s] + text[after:]


def _format_json_element(element: dict, indent: str) -> str:
    inner = indent + "  "
    lines = [indent + "{"]
    items = list(element.items())
    for i, (k, v) in enumerate(items):
        comma = "," if i + 1 < len(items) else ""
        lines.append(f"{inner}{json.dumps(k)}: {json.dumps(v)}{comma}")
    lines.append(indent + "}")
    return "\n".join(lines)
