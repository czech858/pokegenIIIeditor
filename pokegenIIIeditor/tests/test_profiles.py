"""Tests for profile detection and the pokeemerald-expansion data models."""

import tempfile
import unittest
from pathlib import Path

from pokegenIIIeditor import cparse
from pokegenIIIeditor.constants import Constants
from pokegenIIIeditor.maps import MapModel
from pokegenIIIeditor.project import (
    PROFILE_EXPANSION, PROFILE_MASTER, Project, detect_profile, discover_projects,
)
from pokegenIIIeditor.species import SpeciesModel
from pokegenIIIeditor.trainers import TrainerModel
from pokegenIIIeditor.graphics import SpriteManager
from pokegenIIIeditor.species import source_asset

SPECIES_H = """\
enum {
    SPECIES_NONE,
    SPECIES_BULBASAUR,
    SPECIES_IVYSAUR,
    SPECIES_EGG,
    NUM_SPECIES = SPECIES_EGG,
};
"""

GEN1 = """\
#if P_FAMILY_BULBASAUR
    [SPECIES_BULBASAUR] =
    {
        .baseHP = 45,
        .baseAttack = 49,
        .baseDefense = 49,
        .baseSpeed = 45,
        .baseSpAttack = 65,
        .baseSpDefense = 65,
        .types = MON_TYPES(TYPE_GRASS, TYPE_POISON),
        .catchRate = 45,
        .expYield = 64,
        .genderRatio = PERCENT_FEMALE(12.5),
        .eggCycles = 20,
        .friendship = STANDARD_FRIENDSHIP,
        .growthRate = GROWTH_MEDIUM_SLOW,
        .eggGroups = MON_EGG_GROUPS(EGG_GROUP_MONSTER, EGG_GROUP_GRASS),
        .abilities = { ABILITY_OVERGROW, ABILITY_NONE, ABILITY_CHLOROPHYLL },
        .bodyColor = BODY_COLOR_GREEN,
        .noFlip = TRUE,
        .speciesName = _("Bulbasaur"),
        .cryId = CRY_BULBASAUR,
        .natDexNum = NATIONAL_DEX_BULBASAUR,
        .frontPic = gMonFrontPic_Bulbasaur,
        .backPic = gMonBackPic_Bulbasaur,
        .palette = gMonPalette_Bulbasaur,
        .shinyPalette = gMonShinyPalette_Bulbasaur,
        .iconSprite = gMonIcon_Bulbasaur,
        FOOTPRINT(Bulbasaur)
        .levelUpLearnset = sBulbasaurLevelUpLearnset,
        .evolutions = EVOLUTION({EVO_LEVEL, 16, SPECIES_IVYSAUR}),
    },
#endif
"""

GRAPHICS = """\
const u32 gMonFrontPic_Bulbasaur[] = INCGFX_U32("graphics/pokemon/bulbasaur/anim_front.png", ".4bpp.smol");
const u16 gMonPalette_Bulbasaur[] = INCGFX_U16("graphics/pokemon/bulbasaur/normal.pal", ".gbapal");
const u32 gMonBackPic_Bulbasaur[] = INCGFX_U32("graphics/pokemon/bulbasaur/back.png", ".4bpp.smol");
const u16 gMonShinyPalette_Bulbasaur[] = INCGFX_U16("graphics/pokemon/bulbasaur/shiny.pal", ".gbapal");
const u8 gMonIcon_Bulbasaur[] = INCGFX_U8("graphics/pokemon/bulbasaur/icon.png", ".4bpp.rlfast");
const u8 gMonFootprint_Bulbasaur[] = INCGFX_U8("graphics/pokemon/bulbasaur/footprint.png", ".1bpp");
"""

PARTY = """\
=== TRAINER_TEST ===
Name: TEST
Class: Leader
Pic: Leader Roxanne
Gender: Female
Music: Female
Items: Potion / Potion
Double Battle: No
AI: Basic Trainer

Geodude @ Oran Berry
Level: 12
IVs: 12 HP / 12 Atk / 12 Def / 12 SpA / 12 SpD / 12 Spe
- Tackle
- Rock Throw
"""

MAP_JSON = """\
{
  "id": "MAP_TEST_TOWN",
  "name": "TestTown",
  "layout": "LAYOUT_TEST_TOWN",
  "music": "MUS_TEST",
  "region": "REGION_HOENN",
  "weather": "WEATHER_SUNNY",
  "map_type": "MAP_TYPE_ROUTE",
  "allow_cycling": true,
  "object_events": [
    {
      "graphics_id": "OBJ_EVENT_GFX_MAN_1",
      "x": 4,
      "y": 5,
      "elevation": 3,
      "movement_type": "MOVEMENT_TYPE_FACE_DOWN",
      "movement_range_x": 0,
      "movement_range_y": 0,
      "trainer_type": "TRAINER_TYPE_NONE",
      "trainer_sight_or_berry_tree_id": "0",
      "script": "0x0",
      "flag": "0"
    }
  ],
  "warp_events": [],
  "connections": []
}
"""


def make_expansion(root: Path) -> Path:
    (root / "include/constants").mkdir(parents=True)
    (root / "include/constants/species.h").write_text(SPECIES_H)
    (root / "include/constants/moves.h").write_text(
        "enum { MOVE_NONE, MOVE_TACKLE, MOVE_ROCK_THROW, MOVES_COUNT };\n")
    (root / "include/constants/cries.h").write_text(
        "enum { CRY_NONE, CRY_BULBASAUR, CRY_COUNT };\n")
    (root / "include/constants/opponents.h").write_text(
        "#define TRAINER_NONE 0\n#define TRAINER_TEST 1\n")
    (root / "src/data/pokemon/species_info").mkdir(parents=True)
    (root / "src/data/pokemon/species_info.h").write_text(
        '#include "species_info/gen_1_families.h"\n\n'
        "const struct SpeciesInfo gSpeciesInfo[] =\n{\n"
        '#include "species_info/gen_1_families.h"\n};\n')
    (root / "src/data/pokemon/species_info/gen_1_families.h").write_text(GEN1)
    (root / "src/data/graphics").mkdir(parents=True)
    (root / "src/data/graphics/pokemon.h").write_text(GRAPHICS)
    (root / "src/data/trainers.party").write_text(PARTY)
    (root / "data/maps/TestTown").mkdir(parents=True)
    (root / "data/maps/map_groups.json").write_text(
        '{\n  "group_order": ["gMapGroup_Test"],\n  "gMapGroup_Test": ["TestTown"]\n}\n')
    (root / "data/maps/TestTown/map.json").write_text(MAP_JSON)
    (root / "data/layouts").mkdir(parents=True)
    (root / "data/layouts/layouts.json").write_text(
        '{\n  "layouts": [\n    {"id": "LAYOUT_TEST_TOWN", "width": 10, "height": 10}\n  ]\n}\n')
    return root


def make_master(root: Path) -> Path:
    (root / "include/constants").mkdir(parents=True)
    (root / "include/constants/species.h").write_text(SPECIES_H)
    return root


FIRERED_SPECIES_INFO = """\
const struct SpeciesInfo gSpeciesInfo[] =
{
    [SPECIES_BULBASAUR] =
    {
        .baseHP = 45,
        .baseAttack = 49,
        .types = { TYPE_GRASS, TYPE_POISON },
        .speciesName = _("Bulbasaur"),
        .frontPic = gMonFrontPic_Bulbasaur,
        .backPic = gMonBackPic_Bulbasaur,
        .palette = gMonPalette_Bulbasaur,
        .shinyPalette = gMonShinyPalette_Bulbasaur,
        .iconSprite = gMonIcon_Bulbasaur,
    },
};
"""

FIRERED_GRAPHICS = """\
const u32 gMonFrontPic_Bulbasaur[] = INCBIN_U32("graphics/pokemon/bulbasaur/front.4bpp.lz");
const u32 gMonPalette_Bulbasaur[] = INCBIN_U32("graphics/pokemon/bulbasaur/normal.gbapal.lz");
const u32 gMonBackPic_Bulbasaur[] = INCBIN_U32("graphics/pokemon/bulbasaur/back.4bpp.lz");
const u32 gMonShinyPalette_Bulbasaur[] = INCBIN_U32("graphics/pokemon/bulbasaur/shiny.gbapal.lz");
const u8 gMonIcon_Bulbasaur[] = INCBIN_U8("graphics/pokemon/bulbasaur/icon.4bpp");
"""


def make_firered(root: Path) -> Path:
    (root / "include/constants").mkdir(parents=True)
    (root / "include/constants/species.h").write_text(
        "#define SPECIES_NONE 0\n#define SPECIES_BULBASAUR 1\n"
        "#define SPECIES_EGG 2\n#define NUM_SPECIES SPECIES_EGG\n")
    (root / "include/constants/opponents.h").write_text(
        "#define TRAINER_NONE 0\n#define TRAINER_TEST 1\n")
    (root / "src/data/pokemon").mkdir(parents=True)
    (root / "src/data/pokemon/species_info.h").write_text(FIRERED_SPECIES_INFO)
    (root / "src/data/pokemon/pokedex_text_fr.h").write_text("// firered marker\n")
    (root / "src/data/text").mkdir(parents=True)
    (root / "src/data/text/species_names.h").write_text(
        'const u8 gSpeciesNames[][10] = {\n    [SPECIES_BULBASAUR] = _("Bulbasaur"),\n};\n')
    (root / "src/data/pokemon_graphics").mkdir(parents=True)
    (root / "src/data/pokemon_graphics/front_pic_table.h").write_text(
        "const struct CompressedSpriteSheet gMonFrontPicTable[] =\n{\n"
        "    SPECIES_SPRITE(BULBASAUR, gMonFrontPic_Bulbasaur),\n};\n")
    (root / "src/data/pokemon_graphics/back_pic_table.h").write_text(
        "const struct CompressedSpriteSheet gMonBackPicTable[] =\n{\n"
        "    SPECIES_SPRITE(BULBASAUR, gMonBackPic_Bulbasaur),\n};\n")
    (root / "src/data/pokemon_graphics/palette_table.h").write_text(
        "const struct CompressedSpritePalette gMonPaletteTable[] =\n{\n"
        "    SPECIES_PAL(BULBASAUR, gMonPalette_Bulbasaur),\n};\n")
    (root / "src/data/pokemon_graphics/shiny_palette_table.h").write_text(
        "const struct CompressedSpritePalette gMonShinyPaletteTable[] =\n{\n"
        "    SPECIES_SHINY_PAL(BULBASAUR, gMonShinyPalette_Bulbasaur),\n};\n")
    (root / "src/data/pokemon_graphics/footprint_table.h").write_text(
        "const u8 *const gMonFootprintTable[] =\n{\n"
        "    [SPECIES_BULBASAUR] = gMonFootprint_Bulbasaur,\n};\n")
    (root / "src/data/graphics").mkdir(parents=True)
    (root / "src/data/graphics/pokemon.h").write_text(FIRERED_GRAPHICS)
    (root / "src/pokemon_icon.c").write_text(
        "const u8 *const gMonIconTable[] = {\n    [SPECIES_BULBASAUR] = gMonIcon_Bulbasaur,\n};\n"
        "const u8 gMonIconPaletteIndices[] = {\n    [SPECIES_BULBASAUR] = 0,\n};\n")
    (root / "src/pokemon.c").write_text("// minimal\n")
    (root / "src/data/trainers.h").write_text("const struct Trainer gTrainers[] = {\n};\n")
    (root / "src/data/trainer_parties.h").write_text("// none\n")
    (root / "graphics/pokemon/bulbasaur").mkdir(parents=True)
    (root / "graphics/pokemon/bulbasaur/front.png").write_bytes(b"")
    return root


class ProfileTests(unittest.TestCase):
    def test_detection_and_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            exp = make_expansion(base / "pokeemerald-expansion")
            mst = make_master(base / "pokeemerald-master")
            self.assertEqual(detect_profile(exp), PROFILE_EXPANSION)
            self.assertEqual(detect_profile(mst), PROFILE_MASTER)
            found = discover_projects(base)
            self.assertIn(exp.resolve(), found)
            self.assertIn(mst.resolve(), found)

    def test_path_containment(self):
        with tempfile.TemporaryDirectory() as td:
            p = Project(make_master(Path(td) / "proj"))
            with self.assertRaises(Exception):
                p.path("../outside.txt")


class CParseEntryTests(unittest.TestCase):
    def test_designated_entries_with_macros_and_conditionals(self):
        text = """\
#if X
    [A] = { .x = 1, .y = MACRO(2, 3), },
#endif
    [B] = SOME_MACRO(TYPE_A, NAME),
    [C] = 7,
"""
        entries = list(cparse.iter_designated_entries(text))
        self.assertEqual([e.key for e in entries], ["A", "B", "C"])
        self.assertEqual(entries[0].form, "struct")
        self.assertEqual(entries[1].form, "macro")
        self.assertEqual(entries[2].value, "7")

    def test_set_or_insert_field(self):
        value = "{ .a = 1 }"
        self.assertIn(".b = 2", cparse.set_or_insert_struct_field(value, "b", "2"))
        self.assertIn(".a = 3", cparse.set_or_insert_struct_field(value, "a", "3"))


class ExpansionSpeciesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_expansion(Path(self.tmp.name) / "proj")
        self.project = Project(self.root)
        self.model = SpeciesModel(self.project, Constants(self.project))

    def tearDown(self):
        self.tmp.cleanup()

    def test_detail_and_summary(self):
        self.assertEqual(self.project.profile, PROFILE_EXPANSION)
        d = self.model.detail("SPECIES_BULBASAUR")
        self.assertEqual(d.display_name, "Bulbasaur")
        self.assertEqual(d.info["types"], "{TYPE_GRASS, TYPE_POISON}")
        self.assertEqual(d.info["baseHP"], "45")
        self.assertEqual(d.table_values["cry"], "1")
        self.assertEqual(d.graphics["front"]["file"], "graphics/pokemon/bulbasaur/anim_front.png")
        self.assertTrue(self.model.summary_list())

    def test_update_preserves_other_fields(self):
        self.model.update("SPECIES_BULBASAUR", {
            "fields": {"baseHP": "46"}, "display_name": "Bulbasaur",
        })
        text = (self.root / "src/data/pokemon/species_info/gen_1_families.h").read_text()
        self.assertIn(".baseHP = 46", text)
        self.assertIn(".baseAttack = 49", text)
        self.assertIn("MON_TYPES(TYPE_GRASS, TYPE_POISON)", text)

    def test_macro_entry_is_read_only(self):
        text = (self.root / "src/data/pokemon/species_info/gen_1_families.h").read_text()
        text += "\n    [SPECIES_IVYSAUR] = SOME_MACRO(1, 2),\n"
        (self.root / "src/data/pokemon/species_info/gen_1_families.h").write_text(text)
        self.model.reload()
        self.assertEqual(self.model.detail("SPECIES_IVYSAUR").const, "SPECIES_IVYSAUR")
        with self.assertRaises(Exception):
            self.model.update("SPECIES_IVYSAUR", {"fields": {"baseHP": "1"}})


class ExpansionTrainerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_expansion(Path(self.tmp.name) / "proj")
        self.project = Project(self.root)
        self.model = TrainerModel(self.project, Constants(self.project))

    def tearDown(self):
        self.tmp.cleanup()

    def test_detail_and_updates(self):
        d = self.model.detail("TRAINER_TEST")
        self.assertEqual(d["name"], "TEST")
        self.assertEqual(d["fields"]["trainerClass"], "TRAINER_CLASS_LEADER")
        self.assertEqual(d["mons"][0]["species"], "SPECIES_GEODUDE")
        self.assertEqual(d["mons"][0]["moves"], "{MOVE_TACKLE, MOVE_ROCK_THROW}")

        self.model.update_trainer("TRAINER_TEST", {
            "trainerName": "TEST", "doubleBattle": "TRUE"})
        d = self.model.detail("TRAINER_TEST")
        self.assertEqual(d["fields"]["doubleBattle"], "TRUE")

        self.model.update_mon("TRAINER_TEST", 0, {
            "species": "SPECIES_GEODUDE", "lvl": "13", "iv": "20",
            "moves": "{MOVE_TACKLE}", "heldItem": "ITEM_NONE"})
        d = self.model.detail("TRAINER_TEST")
        self.assertEqual(d["mons"][0]["lvl"], "13")
        self.assertEqual(d["mons"][0]["moves"], "{MOVE_TACKLE}")

        d = self.model.add_mon("TRAINER_TEST", {
            "species": "SPECIES_BULBASAUR", "lvl": "10", "iv": "5",
            "moves": "{MOVE_TACKLE}"})
        self.assertEqual(len(d["mons"]), 2)
        d = self.model.remove_mon("TRAINER_TEST", 0)
        self.assertEqual(len(d["mons"]), 1)


class MapModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_expansion(Path(self.tmp.name) / "proj")
        self.project = Project(self.root)
        self.model = MapModel(self.project, Constants(self.project))

    def tearDown(self):
        self.tmp.cleanup()

    def test_list_and_edit_objects(self):
        maps = self.model.list_maps()
        self.assertEqual(len(maps), 1)
        self.assertTrue(maps[0]["is_route"])
        d = self.model.detail("TestTown")
        self.assertEqual(len(d["object_events"]), 1)

        d = self.model.action("TestTown", {
            "action": "object", "index": 0, "fields": {"x": 9, "y": 8}})
        self.assertEqual((d["object_events"][0]["x"], d["object_events"][0]["y"]), (9, 8))

        d = self.model.action("TestTown", {
            "action": "add_object", "fields": {"graphics_id": "OBJ_EVENT_GFX_MAN_1"}})
        self.assertEqual(len(d["object_events"]), 2)

        d = self.model.action("TestTown", {"action": "remove_object", "index": 0})
        self.assertEqual(len(d["object_events"]), 1)

        d = self.model.action("TestTown", {"action": "meta", "fields": {"name": "Renamed"}})
        self.assertEqual(d["name"], "Renamed")


class FireRedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_firered(Path(self.tmp.name) / "pokefirered")
        self.project = Project(self.root)
        self.constants = Constants(self.project)
        self.model = SpeciesModel(self.project, self.constants)

    def tearDown(self):
        self.tmp.cleanup()

    def test_profile_and_source_asset_mapping(self):
        from pokegenIIIeditor.project import PROFILE_FIRERED
        self.assertEqual(self.project.profile, PROFILE_FIRERED)
        self.assertEqual(source_asset("graphics/pokemon/x/front.4bpp.lz"),
                         "graphics/pokemon/x/front.png")
        self.assertEqual(source_asset("graphics/pokemon/x/normal.gbapal.lz"),
                         "graphics/pokemon/x/normal.pal")
        self.assertEqual(source_asset("graphics/pokemon/x/front.png"),
                         "graphics/pokemon/x/front.png")

    def test_species_and_sprite_paths(self):
        from pokegenIIIeditor.firered import FireRedSpeciesModel
        self.assertIsInstance(self.model, FireRedSpeciesModel)
        d = self.model.detail("SPECIES_BULBASAUR")
        self.assertEqual(d.display_name, "Bulbasaur")
        self.assertEqual(d.graphics["front"]["file"], "graphics/pokemon/bulbasaur/front.png")
        sprites = SpriteManager(self.project, self.model).assets_for("SPECIES_BULBASAUR")
        self.assertEqual(sprites["front"]["path"], "graphics/pokemon/bulbasaur/front.png")
        self.assertEqual(sprites["anim_front"]["path"], "graphics/pokemon/bulbasaur/front.png")


if __name__ == "__main__":
    unittest.main()
