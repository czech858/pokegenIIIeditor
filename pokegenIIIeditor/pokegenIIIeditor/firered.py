"""FireRed/LeafGreen specifics on top of the classic (master) species model.

FireRed uses the same table layout as Emerald but keeps the front sprite
definition in ``src/data/graphics/pokemon.h`` (there is no separate
``anim_mon_front_pics.c``), has no still-front/animation tables and stores
graphics as ``INCBIN_*`` build artifacts next to their PNG/PAL sources.
"""

from __future__ import annotations

import re

from . import cparse
from .moves import MovePoolModel
from .project import ProjectError
from .species import (
    GFX_TABLE_DIR, GRAPHICS_DATA_H, GRAPHICS_H, POKEMON_C, SpeciesModel,
)

TMHM_LEARNSETS_H = "src/data/pokemon/tmhm_learnsets.h"
TUTOR_LEARNSETS_H = "src/data/pokemon/tutor_learnsets.h"
PARTY_MENU_H = "src/data/party_menu.h"

FIRERED_SPRITE_FILES = {
    "front": "front.png",
    "back": "back.png",
    "icon": "icon.png",
    "footprint": "footprint.png",
    "palette": "normal.pal",
    "shiny_palette": "shiny.pal",
}


class FireRedSpeciesModel(SpeciesModel):
    TEMPLATE_GFX_KINDS = ("front", "back", "palette", "shiny_palette", "icon", "footprint")

    # ------------------------------------------------------------- add sprites
    def _copy_template_sprites(self, template: str, slug: str) -> None:
        src_dir = self.sprite_dir(template)
        if not src_dir:
            raise ProjectError(f"cannot determine sprite directory for {template}")
        copied = 0
        for fname in FIRERED_SPRITE_FILES.values():
            src = f"{src_dir}/{fname}"
            if not self.project.exists(src):
                continue
            self.project.write_bytes(f"graphics/pokemon/{slug}/{fname}",
                                     self.project.read_bytes(src))
            copied += 1
        if not copied:
            raise ProjectError(f"template {template} has no sprite files")

    def _add_graphic_symbols(self, const: str, camel_name: str, slug: str) -> None:
        text = self.project.read(GRAPHICS_H)
        lines = [
            f"extern const u32 gMonFrontPic_{camel_name}[];",
            f"extern const u32 gMonPalette_{camel_name}[];",
            f"extern const u32 gMonBackPic_{camel_name}[];",
            f"extern const u32 gMonShinyPalette_{camel_name}[];",
            f"extern const u8 gMonIcon_{camel_name}[];",
            f"extern const u8 gMonFootprint_{camel_name}[];",
        ]
        idx = text.rfind("#endif")
        text = text[:idx] + "\n".join(lines) + "\n\n" + text[idx:]
        self.project.write(GRAPHICS_H, text)

        text = self.project.read(GRAPHICS_DATA_H)
        if not text.endswith("\n"):
            text += "\n"
        base = f"graphics/pokemon/{slug}"
        text += (
            f'const u32 gMonFrontPic_{camel_name}[] = INCBIN_U32("{base}/front.4bpp.lz");\n'
            f'const u32 gMonPalette_{camel_name}[] = INCBIN_U32("{base}/normal.gbapal.lz");\n'
            f'const u32 gMonBackPic_{camel_name}[] = INCBIN_U32("{base}/back.4bpp.lz");\n'
            f'const u32 gMonShinyPalette_{camel_name}[] = INCBIN_U32("{base}/shiny.gbapal.lz");\n'
            f'const u8 gMonIcon_{camel_name}[] = INCBIN_U8("{base}/icon.4bpp");\n'
            f'const u8 gMonFootprint_{camel_name}[] = INCBIN_U8("{base}/footprint.1bpp");\n'
        )
        self.project.write(GRAPHICS_DATA_H, text)

    def _add_gfx_table_entries(self, const: str, template: str, camel_name: str) -> None:
        suffix = const[len("SPECIES_"):]
        entries = {
            "front": f"    SPECIES_SPRITE({suffix}, gMonFrontPic_{camel_name}),",
            "back": f"    SPECIES_SPRITE({suffix}, gMonBackPic_{camel_name}),",
            "palette": f"    SPECIES_PAL({suffix}, gMonPalette_{camel_name}),",
            "shiny_palette": f"    SPECIES_SHINY_PAL({suffix}, gMonShinyPalette_{camel_name}),",
            "footprint": f"    [{const}] = gMonFootprint_{camel_name},",
        }
        for kind, entry in entries.items():
            rel, marker, _style = GFX_TABLES_FIRERED[kind]
            self._append_table_entry(rel, marker, entry)

        # Copy coordinates/elevation when the table exists.
        for rel, marker, table in [
            (f"{GFX_TABLE_DIR}/front_pic_coordinates.h", "gMonFrontPicCoords[]", self.front_coords),
            (f"{GFX_TABLE_DIR}/back_pic_coordinates.h", "gMonBackPicCoords[]", self.back_coords),
            (f"{GFX_TABLE_DIR}/enemy_mon_elevation.h", "gEnemyMonElevation[NUM_SPECIES]", self.elevation),
        ]:
            if not self.project.exists(rel):
                continue
            val = table.get(template, "0")
            try:
                self._append_table_entry(rel, marker, f"    [{const}] = {val},")
            except (ProjectError, ValueError):
                continue

    def _add_pokemon_c_entries(self, const: str, template: str, camel_name: str) -> None:
        text = self.project.read(POKEMON_C)
        changed = False
        for marker, table in [
            ("sMonFrontAnimIdsTable", self.front_anim_id),
            ("sMonAnimationDelayTable", self.anim_delay),
        ]:
            try:
                start, end = cparse.find_table(text, marker)
            except ValueError:
                continue
            val = table.get(template, "0")
            body = cparse.insert_before_close(
                text[start:end], end - start, f"    [{const} - 1] = {val},")
            text = text[:start] + body + text[end:]
            changed = True
        if changed:
            self.project.write(POKEMON_C, text)

    def _add_cry_entry(self, const: str, template: str) -> None:
        try:
            text = self.project.read(self.CRY_IDS_H)
            cparse.find_table(text, "gSpeciesIdToCryId[]")
        except (ProjectError, ValueError):
            return
        cry = self.cry_for(template)
        if cry is None:
            return
        self._append_table_entry(
            self.CRY_IDS_H, "gSpeciesIdToCryId[]", f"    [{const} - 276] = {cry},")

    CRY_IDS_H = "src/data/pokemon/cry_ids.h"

    def _add_tmhm_tutor(self, const: str, template: str) -> None:
        for rel, marker in [
            (TMHM_LEARNSETS_H, "sTMHMLearnsets[][2]"),
            (TUTOR_LEARNSETS_H, "sTutorLearnsets[]"),
        ]:
            text = self.project.read(rel)
            start, end = cparse.find_table(text, marker)
            body = text[start:end]
            tpl_val = None
            for e in cparse.iter_table_entries(body):
                if e.key == template:
                    tpl_val = e.value
                    break
            if tpl_val is None:
                continue
            entry = f"    [{const}] = {tpl_val},"
            body = cparse.insert_before_close(body, len(body), entry)
            self.project.write(rel, text[:start] + body + text[end:])


class FireRedMovePoolModel(MovePoolModel):
    def _parse_tmhm_list(self) -> list[str]:
        text = self.project.read(PARTY_MENU_H)
        start, end = cparse.find_table(text, "sTMHMMoves[]")
        out = []
        for e in cparse.iter_table_entries(text[start:end]):
            val = e.value.strip()
            if val.startswith("MOVE_"):
                out.append(val)
        if not out:
            out = [v.strip() for v in cparse.split_top_level(text[start:end])
                   if v.strip().startswith("MOVE_")]
        return out

    def _parse_tutor_list(self) -> list[dict]:
        text = self.project.read(TUTOR_LEARNSETS_H)
        start, end = cparse.find_table(text, "sTutorMoves[TUTOR_MOVE_COUNT]")
        return [{"key": e.key, "move": e.value.strip()}
                for e in cparse.iter_table_entries(text[start:end])]

    def get_tmhm(self, species: str) -> list[str]:
        text = self.project.read(TMHM_LEARNSETS_H)
        start, end = cparse.find_table(text, "sTMHMLearnsets[][2]")
        for e in cparse.iter_table_entries(text[start:end]):
            if e.key == species:
                found = {"MOVE_" + n.split("_", 1)[1]
                         for n in re.findall(r"TMHM\((\w+)\)", e.value)
                         if "_" in n}
                return [mv for mv in self.tmhm_moves if mv in found]
        return []

    def _tmhm_item(self, move: str) -> str:
        idx = self.tmhm_moves.index(move)
        num_tm = _define_int(self.project, "include/constants/items.h",
                             "NUM_TECHNICAL_MACHINES", 50)
        suffix = move[len("MOVE_"):]
        if idx < num_tm:
            return f"TM{idx + 1:02d}_{suffix}"
        return f"HM{idx - num_tm + 1:02d}_{suffix}"

    def set_tmhm(self, species: str, moves: list[str]) -> list[str]:
        self._require(species)
        bad = [m for m in moves if m not in self.tmhm_moves]
        if bad:
            raise ProjectError(f"not a TM/HM move: {', '.join(bad)}")
        selected = [m for m in self.tmhm_moves if m in set(moves)]
        if selected:
            value = ("TMHM_LEARNSET("
                     + "\n                                        | ".join(
                         f"TMHM({self._tmhm_item(m)})" for m in selected)
                     + ")")
        else:
            value = "TMHM_LEARNSET(0)"
        self._set_entry(TMHM_LEARNSETS_H, "sTMHMLearnsets[][2]", species, value)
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
        value = ("\n                        | ".join(f"TUTOR({m})" for m in selected)
                 if selected else "0")
        self._set_entry(TUTOR_LEARNSETS_H, "sTutorLearnsets[]", species, value)
        return self.get_tutor(species)

    def _set_entry(self, rel: str, marker: str, species: str, value: str) -> None:
        text = self.project.read(rel)
        start, end = cparse.find_table(text, marker)
        body = text[start:end]
        for e in cparse.iter_table_entries(body):
            if e.key == species:
                body = cparse.replace_span(body, e.start, e.end, value)
                break
        else:
            body = cparse.insert_before_close(body, len(body),
                                              f"    [{species}] = {value},")
        with self.project.backup_session(f"edit learnset {species}"):
            self.project.write(rel, text[:start] + body + text[end:])


def _define_int(project, rel: str, name: str, default: int) -> int:
    m = re.search(rf"#define\s+{re.escape(name)}\s+(\d+)", project.read(rel))
    return int(m.group(1)) if m else default


GFX_TABLES_FIRERED = {
    "front": (f"{GFX_TABLE_DIR}/front_pic_table.h", "gMonFrontPicTable[]", "sprite"),
    "back": (f"{GFX_TABLE_DIR}/back_pic_table.h", "gMonBackPicTable[]", "sprite"),
    "palette": (f"{GFX_TABLE_DIR}/palette_table.h", "gMonPaletteTable[]", "pal"),
    "shiny_palette": (f"{GFX_TABLE_DIR}/shiny_palette_table.h", "gMonShinyPaletteTable[]", "shiny_pal"),
    "footprint": (f"{GFX_TABLE_DIR}/footprint_table.h", "gMonFootprintTable[]", "plain"),
}
