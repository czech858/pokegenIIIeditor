"""Tests for the ability editor and the script editor backend."""

import tempfile
import unittest
from pathlib import Path

from pokegenIIIeditor.abilities import AbilityModel
from pokegenIIIeditor.constants import Constants
from pokegenIIIeditor.project import Project
from pokegenIIIeditor.scripts import ScriptModel

SPECIES_H = "enum { SPECIES_NONE, SPECIES_BULBASAUR, SPECIES_EGG, NUM_SPECIES = SPECIES_EGG };\n"

ABILITIES_CONST = """\
#define ABILITY_NONE 0
#define ABILITY_STENCH 1
#define ABILITIES_COUNT 2
"""

CLASSIC_ABILITIES = """\
static const u8 sNoneDescription[] = _("No special ability.");
static const u8 sStenchDescription[] = _("Helps repel wild POKéMON.");

const u8 gAbilityNames[ABILITIES_COUNT][ABILITY_NAME_LENGTH + 1] =
{
    [ABILITY_NONE] = _("-------"),
    [ABILITY_STENCH] = _("STENCH"),
};

const u8 *const gAbilityDescriptionPointers[ABILITIES_COUNT] =
{
    [ABILITY_NONE] = sNoneDescription,
    [ABILITY_STENCH] = sStenchDescription,
};
"""

EXPANSION_ABILITIES = """\
const struct AbilityInfo gAbilitiesInfo[ABILITIES_COUNT] =
{
    [ABILITY_NONE] =
    {
        .name = _("-------"),
        .description = COMPOUND_STRING("No Ability."),
        .aiRating = 0,
    },
    [ABILITY_STENCH] =
    {
        .name = _("Stench"),
        .description = COMPOUND_STRING("Moves may cause flinching."),
        .aiRating = 1,
        .breakable = TRUE,
    },
};
"""

BATTLE_SCRIPTS = """\
gBattleScriptsForMoveEffects::
	.4byte BattleScript_A                    @ EFFECT_A
	.4byte BattleScript_B                    @ EFFECT_B

BattleScript_A::
	end

BattleScript_B::
	end

BattleScript_TestAbility::
	end
"""

ANIM_TABLE = """\
const union AnimCmd *const sAnimTable_Test[] = {
    ANIMCMD_FRAME(0, 1),
    ANIMCMD_END,
};
"""

EVENT_MACROS = """\
.macro goto target:req
	goto \\target
.endm

.macro end
	.byte 0x02
.endm
"""

CONSTANTS_H = """\
#define FLAG_TEST 1
#define VAR_TEST 2
#define MOVE_TACKLE 1
"""


def make_project(root: Path, files: dict[str, str]) -> Path:
    (root / "include/constants").mkdir(parents=True)
    (root / "include/constants/species.h").write_text(SPECIES_H)
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    return root


class AbilityModelTests(unittest.TestCase):
    def test_classic_names_and_descriptions(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_project(Path(td) / "proj", {
                "include/constants/abilities.h": ABILITIES_CONST,
                "include/constants/pokemon.h": "#define ABILITY_NAME_LENGTH 12\n",
                "src/data/text/abilities.h": CLASSIC_ABILITIES,
            })
            model = AbilityModel(Project(root), Constants(Project(root)))
            rows = model.summary_list()
            self.assertEqual(rows[1]["const"], "ABILITY_STENCH")
            self.assertEqual(rows[1]["name"], "STENCH")
            self.assertEqual(rows[1]["description"], "Helps repel wild POKéMON.")

            d = model.update("ABILITY_STENCH", {
                "name": "SMELL", "description": "A new description."})
            self.assertEqual(d["name"], "SMELL")
            self.assertEqual(d["description"], "A new description.")
            text = (root / "src/data/text/abilities.h").read_text()
            self.assertIn('[ABILITY_STENCH] = _("SMELL")', text)
            self.assertIn('sStenchDescription[] = _("A new description.")', text)

    def test_expansion_fields(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_project(Path(td) / "proj", {
                "include/constants/abilities.h": ABILITIES_CONST,
                "src/data/abilities.h": EXPANSION_ABILITIES,
                "src/data/trainers.party": "",
            })
            project = Project(root)
            self.assertEqual(project.profile, "expansion")
            model = AbilityModel(project, Constants(project))
            d = model.detail("ABILITY_STENCH")
            self.assertEqual(d["fields"]["aiRating"], "1")
            self.assertEqual(d["fields"]["breakable"], "TRUE")

            d = model.update("ABILITY_STENCH", {
                "name": "Stench", "description": "New text.",
                "fields": {"aiRating": "5", "breakable": "FALSE"}})
            self.assertEqual(d["fields"]["aiRating"], "5")
            self.assertEqual(d["fields"]["breakable"], "FALSE")
            text = (root / "src/data/abilities.h").read_text()
            self.assertIn(".aiRating = 5", text)
            self.assertIn(".breakable = FALSE", text)
            self.assertIn('.description = COMPOUND_STRING("New text.")', text)


class ScriptModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_project(Path(self.tmp.name) / "proj", {
            "include/constants/misc.h": CONSTANTS_H,
            "asm/macros/event.inc": EVENT_MACROS,
            "data/battle_scripts_1.s": BATTLE_SCRIPTS,
            "src/data/object_events/object_event_anims.h": ANIM_TABLE,
            "src/battle_util.c": (
                "void f(void) {\n"
                "    if (ability == ABILITY_TEST)\n"
                "        gBattlescriptCurrInstr = BattleScript_TestAbility;\n"
                "}\n"),
            "src/data/battle_move_effects.h": (
                "const struct BattleMoveEffect gBattleMoveEffects[NUM_BATTLE_MOVE_EFFECTS] =\n"
                "{\n    [EFFECT_HIT] =\n    {\n        .battleTvScore = 1,\n    },\n};\n"),
        })
        self.project = Project(self.root)
        self.model = ScriptModel(self.project, Constants(self.project))

    def tearDown(self):
        self.tmp.cleanup()

    def test_symbols_and_lists(self):
        sym = self.model.symbols()
        self.assertIn("FLAG_TEST", sym["variables"])
        self.assertIn("MOVE_TACKLE", sym["constants"])
        self.assertIn("goto", sym["commands"])
        self.assertIn("BattleScript_A", sym["labels"])

        lists = {l["label"]: l for l in self.model.lists()}
        self.assertIn("gBattleScriptsForMoveEffects", lists)
        self.assertEqual(lists["gBattleScriptsForMoveEffects"]["group"], "Move effects")
        self.assertIn("sAnimTable_Test", lists)
        self.assertEqual(lists["sAnimTable_Test"]["group"], "Object effects")

    def test_insert_into_asm_list(self):
        lid = "asm:data/battle_scripts_1.s:gBattleScriptsForMoveEffects"
        d = self.model.insert(lid, 0, "printstring 1\nwaitmessage\nend",
                              label="Script_New_Test")
        self.assertEqual(d["entries"][0]["value"], "Script_New_Test")
        text = (self.root / "data/battle_scripts_1.s").read_text()
        self.assertIn(".4byte Script_New_Test", text)
        self.assertIn("Script_New_Test::", text)
        self.assertIn("printstring 1", text)

    def test_insert_into_anim_table(self):
        lid = "anim:src/data/object_events/object_event_anims.h:sAnimTable_Test"
        self.model.insert(lid, None, "ANIMCMD_FRAME(2, 3),")
        text = (self.root / "src/data/object_events/object_event_anims.h").read_text()
        self.assertLess(text.index("ANIMCMD_FRAME(2, 3)"), text.index("ANIMCMD_END"))

    def test_insert_into_struct_list(self):
        lid = "struct:src/data/battle_move_effects.h:gBattleMoveEffects"
        d = self.model.insert(lid, 0, "end", label="Script_Effect_Test")
        self.assertEqual(d["entries"][0]["field"], "Script_Effect_Test")
        text = (self.root / "src/data/battle_move_effects.h").read_text()
        self.assertIn(".battleScript = Script_Effect_Test", text)

    def test_script_crud(self):
        lid = "asm:data/battle_scripts_1.s:gBattleScriptsForMoveEffects"
        info = self.model.script_info("BattleScript_A")
        self.assertEqual(info["file"], "data/battle_scripts_1.s")
        self.assertIn("end", info["body"])

        saved = self.model.save_script("BattleScript_A", "waitmessage\nend")
        self.assertEqual(saved["body"], "waitmessage\nend")

        dup = self.model.duplicate_script("BattleScript_A", "BattleScript_A_Copy")
        self.assertEqual(dup["label"], "BattleScript_A_Copy")

        renamed = self.model.rename_script("BattleScript_A_Copy", "BattleScript_A_Renamed")
        self.assertEqual(renamed["label"], "BattleScript_A_Renamed")

        self.model.assign(lid, 1, "BattleScript_A_Renamed")
        detail = self.model.list_detail(lid)
        self.assertEqual(detail["entries"][1]["value"], "BattleScript_A_Renamed")

        out = self.model.delete_script("BattleScript_A_Renamed")
        self.assertEqual(out["deleted"], "BattleScript_A_Renamed")
        self.assertNotIn("BattleScript_A_Renamed", self.model._labels)
        text = (self.root / "data/battle_scripts_1.s").read_text()
        self.assertNotIn(".4byte BattleScript_A_Renamed", text)

    def test_ability_scripts(self):
        data = self.model.ability_scripts("ABILITY_TEST")
        labels = [s["label"] for s in data["scripts"]]
        self.assertIn("BattleScript_TestAbility", labels)
        self.assertTrue(data["lists"])


class AbilityCreationTests(unittest.TestCase):
    def test_create_classic_ability_with_shared_effect(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_project(Path(td) / "proj", {
                "include/constants/abilities.h": ABILITIES_CONST,
                "include/constants/pokemon.h": "#define ABILITY_NAME_LENGTH 12\n",
                "src/data/text/abilities.h": CLASSIC_ABILITIES,
                "src/battle_util.c": (
                    "void f(void) {\n"
                    "    switch (ability) {\n"
                    "        case ABILITY_STENCH:\n"
                    "            break;\n"
                    "    }\n"
                    "    if (ability == ABILITY_STENCH)\n"
                    "        gBattlescriptCurrInstr = BattleScript_X;\n"
                    "}\n"),
            })
            model = AbilityModel(Project(root), Constants(Project(root)))
            d = model.create({"suffix": "NEW_ABILITY", "display_name": "New Ability",
                              "description": "Does things.",
                              "template": "ABILITY_STENCH", "share_effect": True})
            self.assertEqual(d["const"], "ABILITY_NEW_ABILITY")
            const_text = (root / "include/constants/abilities.h").read_text()
            self.assertIn("#define ABILITY_NEW_ABILITY 2", const_text)
            self.assertIn("#define ABILITIES_COUNT 3", const_text)
            names = (root / "src/data/text/abilities.h").read_text()
            self.assertIn('[ABILITY_NEW_ABILITY] = _("New Ability")', names)
            self.assertIn('sNewAbilityDescription[] = _("Does things.")', names)
            ctext = (root / "src/battle_util.c").read_text()
            self.assertIn("case ABILITY_NEW_ABILITY:", ctext)
            self.assertIn(
                "(ability == ABILITY_STENCH || ability == ABILITY_NEW_ABILITY)", ctext)
            self.assertTrue(model.effect_sites("ABILITY_NEW_ABILITY"))

    def test_create_expansion_ability(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_project(Path(td) / "proj", {
                "include/constants/abilities.h": (
                    "enum {\n    ABILITY_NONE,\n    ABILITY_STENCH,\n"
                    "    ABILITIES_COUNT_GEN9,\n"
                    "    ABILITIES_COUNT = ABILITIES_COUNT_GEN9,\n};\n"),
                "src/data/abilities.h": EXPANSION_ABILITIES,
                "src/data/trainers.party": "",
                "src/battle_util.c": "void f(void) {\n    if (ability == ABILITY_STENCH) {}\n}\n",
            })
            project = Project(root)
            model = AbilityModel(project, Constants(project))
            d = model.create({"suffix": "NEW_ABILITY", "display_name": "New Ability",
                              "description": "Does things.",
                              "template": "ABILITY_STENCH", "share_effect": True})
            self.assertEqual(d["const"], "ABILITY_NEW_ABILITY")
            text = (root / "include/constants/abilities.h").read_text()
            self.assertIn("ABILITY_NEW_ABILITY,", text)
            self.assertIn("ABILITIES_COUNT = ABILITY_NEW_ABILITY + 1", text)
            info = (root / "src/data/abilities.h").read_text()
            self.assertIn("[ABILITY_NEW_ABILITY] =", info)
            self.assertIn('.name = _("New Ability")', info)
            self.assertIn('(ability == ABILITY_STENCH || ability == ABILITY_NEW_ABILITY)',
                          (root / "src/battle_util.c").read_text())


if __name__ == "__main__":
    unittest.main()
