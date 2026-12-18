"""Sprite linking: validate/convert PNG and palette files, read and write them."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import pngtool
from .project import Project, ProjectError
from .species import SpeciesModel

# asset id -> (file name, graphics-table kind, spec kind)
ASSETS = {
    "front": ("front.png", "still_front", "front"),
    "anim_front": ("anim_front.png", "front", "anim_front"),
    "back": ("back.png", "back", "back"),
    "icon": ("icon.png", "icon", "icon"),
    "footprint": ("footprint.png", "footprint", "footprint"),
    "normal_pal": ("normal.pal", "palette", "palette"),
    "shiny_pal": ("shiny.pal", "shiny_palette", "palette"),
}

# FireRed/LeafGreen keep a single 64x64 front.png and no still-front table.
FIRERED_ASSETS = dict(ASSETS)
FIRERED_ASSETS.update({
    "front": ("front.png", "front", "front"),
    "anim_front": ("front.png", "front", "front"),
})

SPECS = {
    "front": {"w": 64, "h": 64, "max_colors": 16, "kind": "png"},
    "anim_front": {"w": 64, "h": 128, "max_colors": 16, "kind": "png"},
    "back": {"w": 64, "h": 64, "max_colors": 16, "kind": "png"},
    "icon": {"w": 32, "h": 64, "max_colors": 16, "kind": "png"},
    "footprint": {"w": 16, "h": 16, "max_colors": 2, "kind": "png"},
    "palette": {"colors": 16, "kind": "pal"},
}

# Expansion keeps a single 64x128 front sheet (anim_front.png), so the
# "front" asset uses the animation dimensions there.
EXPANSION_SPECS = dict(SPECS)
EXPANSION_SPECS["front"] = {"w": 64, "h": 128, "max_colors": 16, "kind": "png"}



def resolve_asset_path(project: Project, rel: str | None) -> str | None:
    """Return an existing source path, looking one directory deeper if needed.

    Some FireRed species (Castform, Deoxys, ...) keep their form assets in
    subdirectories while the graphics header names the parent path.
    """
    if not rel or project.exists(rel):
        return rel
    p = project.path(rel)
    try:
        candidates = sorted(p.parent.glob("*/" + p.name))
    except OSError:
        return rel
    existing = []
    for cand in candidates:
        try:
            r = str(cand.relative_to(project.root))
        except ValueError:
            continue
        if project.exists(r):
            existing.append(r)
    if not existing:
        return rel
    for r in existing:
        if "normal" in Path(r).parts:
            return r
    return existing[0]


@dataclass
class ValidationResult:
    ok: bool
    message: str
    data: bytes = b""
    meta: dict | None = None


def parse_pal(data: bytes) -> list[tuple[int, int, int]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ProjectError("palette is not a text JASC-PAL file")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) < 3 or lines[0] != "JASC-PAL":
        raise ProjectError("palette must start with 'JASC-PAL'")
    if lines[1] != "0100":
        raise ProjectError("unsupported JASC-PAL version (expected 0100)")
    try:
        count = int(lines[2])
    except ValueError:
        raise ProjectError("invalid colour count in palette")
    colors = []
    for line in lines[3:3 + count]:
        parts = line.split()
        if len(parts) < 3:
            raise ProjectError(f"invalid palette line: {line!r}")
        try:
            r, g, b = (int(p) for p in parts[:3])
        except ValueError:
            raise ProjectError(f"invalid palette line: {line!r}")
        if not all(0 <= v <= 255 for v in (r, g, b)):
            raise ProjectError(f"palette component out of range: {line!r}")
        colors.append((r, g, b))
    if len(colors) != count:
        raise ProjectError(f"palette declares {count} colours but has {len(colors)}")
    return colors


def build_pal(colors: list[tuple[int, int, int]]) -> bytes:
    lines = ["JASC-PAL", "0100", str(len(colors))]
    lines += [f"{r} {g} {b}" for (r, g, b) in colors]
    return ("\n".join(lines) + "\n").encode()


def validate_asset(asset: str, data: bytes,
                   specs: dict | None = None,
                   assets: dict | None = None) -> ValidationResult:
    assets = assets or ASSETS
    if asset not in assets:
        raise ProjectError(f"unknown sprite asset: {asset}")
    specs = specs or SPECS
    spec_kind = assets[asset][2]
    spec = specs[spec_kind]
    if spec["kind"] == "pal":
        try:
            colors = parse_pal(data)
        except ProjectError as exc:
            return ValidationResult(False, str(exc))
        if len(colors) != spec["colors"]:
            return ValidationResult(
                False, f"palette must have exactly {spec['colors']} colours (got {len(colors)})")
        return ValidationResult(True, "ok", data, {"colors": len(colors)})
    try:
        info = pngtool.parse_png(data)
    except pngtool.PngError as exc:
        return ValidationResult(False, f"invalid PNG: {exc}")
    if (info.width, info.height) != (spec["w"], spec["h"]):
        return ValidationResult(
            False,
            f"expected {spec['w']}x{spec['h']} PNG, got {info.width}x{info.height}")
    try:
        converted, notes = pngtool.ensure_indexed(data, spec["max_colors"])
    except pngtool.PngError as exc:
        return ValidationResult(False, f"cannot use PNG: {exc}")
    cinfo = pngtool.parse_png(converted)
    if len(cinfo.palette) > spec["max_colors"]:
        return ValidationResult(
            False, f"PNG uses {len(cinfo.palette)} colours (max {spec['max_colors']})")
    return ValidationResult(
        True, "; ".join(notes) or "ok", converted,
        {"width": cinfo.width, "height": cinfo.height,
         "colors": len(cinfo.palette), "indexed": cinfo.is_indexed})


class SpriteManager:
    def __init__(self, project: Project, species: SpeciesModel):
        self.project = project
        self.species = species
        profile = getattr(project, "profile", "master")
        self.specs = EXPANSION_SPECS if profile == "expansion" else SPECS
        self.assets = FIRERED_ASSETS if profile == "firered" else ASSETS

    def assets_for(self, name: str) -> dict[str, dict]:
        detail = self.species.detail(name)
        out = {}
        for asset, (fname, table_kind, spec_kind) in self.assets.items():
            spec = self.specs[spec_kind]
            g = detail.graphics.get(table_kind)
            rel = resolve_asset_path(self.project, g.get("file") if g else None)
            entry = {
                "asset": asset,
                "file": fname,
                "symbol": g.get("symbol") if g else None,
                "path": rel,
                "exists": bool(rel and self.project.exists(rel)),
                "writable": bool(rel and rel.endswith((".png", ".pal"))),
                "spec": spec,
                "kind": spec["kind"],
            }
            if rel and self.project.exists(rel) and entry["writable"]:
                try:
                    data = self.project.read_bytes(rel)
                    if entry["kind"] == "png":
                        info = pngtool.parse_png(data)
                        entry["meta"] = {"width": info.width, "height": info.height,
                                         "colors": info.num_colors,
                                         "indexed": info.is_indexed}
                    else:
                        entry["meta"] = {"colors": len(parse_pal(data))}
                except Exception as exc:  # noqa: BLE001 - surfaced to the UI
                    entry["meta"] = {"error": str(exc)}
            out[asset] = entry
        return out

    def read_asset(self, name: str, asset: str) -> tuple[str, bytes]:
        info = self.assets_for(name)[asset]
        if not info["path"]:
            raise ProjectError(f"{name} has no {asset} asset")
        return info["path"], self.project.read_bytes(info["path"])

    def save_asset(self, name: str, asset: str, data: bytes) -> dict:
        info = self.assets_for(name)[asset]
        if not info["path"]:
            raise ProjectError(f"{name} has no {asset} asset to write")
        if not info.get("writable"):
            raise ProjectError(
                f"{asset} for {name} is a generated build artifact ({info['path']}); "
                "edit the source PNG/PAL instead")
        result = validate_asset(asset, data, self.specs, self.assets)
        if not result.ok:
            raise ProjectError(result.message)
        with self.project.backup_session(f"sprite {asset} for {name}"):
            self.project.write_bytes(info["path"], result.data)
        return {"path": info["path"], "message": result.message, "meta": result.meta}

    def save_asset_base64(self, name: str, asset: str, b64: str) -> dict:
        try:
            data = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            raise ProjectError("upload is not valid base64")
        return self.save_asset(name, asset, data)

    def copy_from(self, target: str, source: str) -> list[dict]:
        if target == source:
            raise ProjectError("source and target are the same species")
        src_assets = self.assets_for(source)
        out = []
        with self.project.backup_session(f"copy sprites {source} -> {target}"):
            for asset in self.assets:
                src = src_assets[asset]
                if not src["path"] or not src["exists"]:
                    continue
                data = self.project.read_bytes(src["path"])
                result = validate_asset(asset, data, self.specs, self.assets)
                if not result.ok:
                    raise ProjectError(f"{source} {asset}: {result.message}")
                tgt = self.assets_for(target)[asset]
                if not tgt["path"] or not tgt.get("writable"):
                    continue
                self.project.write_bytes(tgt["path"], result.data)
                out.append({"asset": asset, "path": tgt["path"], "message": result.message})
        return out
