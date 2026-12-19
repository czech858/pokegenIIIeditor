# HANDOFF — pokegenIIIeditor (master + expansion + firered)

> Keep this file updated whenever a decision, file layout or TODO changes.
> Last update: cross-compatibility work for pokeemerald-expansion
> (mon, object, route, trainer, sprite), pokefirered-master, and the startup
> codebase selector.

## 1. Goal

A browser-based editor for poke decompilation checkouts that supports:

- **pokeemerald-master** (classic layout) with all its existing features;
- **pokeemerald-expansion** for mon, object, route, trainer and sprite data;
- **pokefirered-master** (FireRed/LeafGreen) for the same domains;
- an **abilities** editor (names, descriptions, expansion data fields);
- a **script editor** with autocomplete of constants/variables/commands/labels
  that can insert scripts into discovered script lists (move effects, ability
  script lists, object animation tables, ...);
- a startup dialog to choose which codebase is edited;
- strict confinement: every read/write goes through the selected project root.

No third-party Python packages: stdlib backend + plain HTML/CSS/JS.

## 2. Environment

- Projects:
  - `/home/dietpi/Projects/pokeemerald-master` (85 MB)
  - `/home/dietpi/Projects/pokeemerald-expansion-master` (276 MB, v1.18.1)
  - `/home/dietpi/Projects/pokefirered-master` (FireRed/LeafGreen)
- Editor: `/home/dietpi/Projects/pokeditor-main/pokemon_editor`
- Platform: Linux aarch64 (DietPi), Python 3.13.
- Tests: `cd pokemon_editor && python3 -m unittest discover -s tests -v`
- Write tests are run against throwaway copies (e.g. `/tmp/opencode/exp-test`,
  `/tmp/opencode/fr-test`).

## 3. Key design decisions

1. **Profile detection** lives in `project.py` (`detect_profile`): expansion if
   `src/data/trainers.party`, `src/data/moves_info.h` or
   `src/data/pokemon/species_info/` exists; firered if
   `src/data/pokemon/pokedex_text_fr.h`, `include/constants/quest_log.h` or a
   FireRed/LeafGreen `config.mk` marker exists; otherwise master.
   `Project.profile` is set at construction.
2. **One active project per server.** `Api.project` is the only source of project
   data; `POST /api/project` swaps it under `WRITE_LOCK` and clears every cached
   model. All models are constructed from `self.project`, and `Project.path()`
   rejects paths escaping `Project.root`, so edits cannot leak into another
   checkout.
3. **Dispatcher instead of parallel apps.** Master models keep their code and
   subclasses are selected in `__new__`:
   `SpeciesModel` (`ExpansionSpeciesModel`, `FireRedSpeciesModel`),
   `TrainerModel` (`ExpansionTrainerModel`),
   `MovePoolModel` (`ExpansionMovePoolModel`, `FireRedMovePoolModel`),
   `EvolutionModel` (`ExpansionEvolutionModel`).
   `get_move_detail` / `get_item_detail` dispatch by profile.
4. **Text-preserving edits.** All writes edit the original text spans
   (`cparse` helpers, JSON span helpers from `encounters.py`) rather than
   re-serializing whole data files, so formatting/comments survive.
5. Every write still goes through `Project.write` → backup session + atomic
   replace.

## 4. Expansion data map

| Domain | Files |
| --- | --- |
| Species | `src/data/pokemon/species_info.h`, `species_info/gen_*_families.h` |
| Species constants | `include/constants/species.h` (enum, `SPECIES_EGG = SPECIES_CUSTOM_END`) |
| Sprite defs/assets | `src/data/graphics/pokemon.h`, `graphics/pokemon/<slug>/` |
| Cries | `include/constants/cries.h` |
| Moves | `src/data/moves_info.h` (`gMovesInfo[MOVES_COUNT_ALL]`) |
| Items | `src/data/items.h` (`gItemsInfo[]`) |
| Level-up | `src/data/pokemon/level_up_learnsets/gen_*.h` |
| TM/tutor | `src/data/pokemon/all_learnables.json`, `include/constants/tms_hms.h` |
| Egg moves | `src/data/pokemon/egg_moves.h` |
| Trainers | `src/data/trainers.party`, `trainers_frlg.party`, `battle_partners.party` |
| Trainer constants | `include/constants/opponents.h`, `opponents_frlg.h`, `battle_partner.h` |
| Maps/routes | `data/maps/*/map.json`, `data/maps/map_groups.json`, `data/layouts/layouts.json` |
| Object graphics | `include/constants/event_objects.h`, `src/data/object_events/object_event_graphics_info*.h`, `object_event_pic_tables.h`, `object_event_graphics.h` |

FireRed/LeafGreen (mostly Emerald-shaped):

| Domain | Files |
| --- | --- |
| Marker | `src/data/pokemon/pokedex_text_fr.h`, `include/constants/quest_log.h`, `config.mk` |
| Species | `src/data/pokemon/species_info.h` (inline `gSpeciesInfo[]`), `include/constants/species.h` (`#define SPECIES_EGG`) |
| Sprites | `src/data/pokemon_graphics/*`, `src/data/graphics/pokemon.h` (`INCBIN_*` → source PNG/PAL) |
| Graphics sources | `graphics/pokemon/<slug>/*.png|.pal` (some forms in subdirectories) |
| Moves | `src/data/battle_moves.h` |
| Items | `src/data/items.json` (rendered into `src/data/items.h` at build time) |
| TM/HM | `src/data/pokemon/tmhm_learnsets.h` (`sTMHMLearnsets[][2]`) |
| Tutors | `src/data/pokemon/tutor_learnsets.h` (`sTutorMoves`, `sTutorLearnsets`) |
| Trainers | `src/data/trainers.h`, `src/data/trainer_parties.h`, `include/constants/opponents.h` |

Abilities and script lists:

| Domain | Files |
| --- | --- |
| Abilities (classic/FireRed) | `src/data/text/abilities.h` (`gAbilityNames`, `gAbilityDescriptionPointers`, `s*Description`), `include/constants/abilities.h` |
| Abilities (expansion) | `src/data/abilities.h` (`gAbilitiesInfo[ABILITIES_COUNT]`) |
| Script lists (asm) | `data/**/*.s`, `data/**/*.inc`, `asm/**/*.s` (pointer lists such as `gBattleScriptsForMoveEffects`, `gBattlescriptsForUsingItem`, ability lists when present) |
| Script lists (object) | `src/data/object_events/object_event_anims.h` and other `sAnimTable_*` tables |
| Script lists (expansion move effects) | `src/data/battle_move_effects.h` (`gBattleMoveEffects`, `.battleScript`) |
| Autocomplete symbols | `include/constants/**/*.h`, `asm/macros/*.inc`, script labels in `data/**/*.s|.inc` |

## 5. File layout changes

```
pokegenIIIeditor/
├── project.py              + detect_profile, discover_projects, is_project_dir
├── __main__.py             + startup codebase selection (CLI)
├── server.py               + /api/projects, /api/project, /api/maps,
│                             /api/object_assets and project switching
├── constants.py            profile-aware AI flags / move targets; tolerant groups
├── cparse.py               + iter_designated_entries, set_or_insert_struct_field,
│                             preprocessor-aware struct field parsing
├── species.py              + ExpansionSpeciesModel dispatch
├── expansion_species.py    split-header species model, sprite mapping, add
├── moves.py                + expansion dispatch
├── expansion_moves.py      moves, items, move pool, evolutions
├── items.py                + expansion dispatch
├── trainers.py             + ExpansionTrainerModel dispatch
├── expansion_trainers.py   .party parser/editor
├── maps.py                 map/route/object-event model + object graphics
├── abilities.py            ability names/descriptions/fields
├── scripts.py              symbol index, script-list discovery, insertion
├── graphics.py             profile-specific sprite specs
├── firered.py              FireRed/LeafGreen species/move-pool specifics
├── creators.py             non-master specs hidden / create rejected
├── validation.py           expansion-safe checks
└── web/                    startup codebase dialog, Maps & Routes tab
tests/
├── test_core.py            (unchanged) 13 tests
└── test_profiles.py        profile + expansion model tests
```

## 6. Status

- [x] Profile detection and discovery.
- [x] Startup codebase selection: CLI prompt and web dialog; runtime switching.
- [x] Species: list/summary/detail/edit/add for expansion split headers.
- [x] Sprites: front/back/icon/footprint/palettes for expansion.
- [x] Moves/items detail; level-up/TM/tutor/egg pools; inline evolutions.
- [x] Trainers: `.party` list/detail/edit/add/remove mon, header fields.
- [x] Maps/routes: list/detail, metadata, object events, connections.
- [x] Encounters (same JSON schema) for both profiles.
- [x] FireRed/LeafGreen profile: species/sprite/add-species, TM/HM + tutor pools,
      trainers, maps/routes/objects.
- [x] Abilities editor for master, expansion and FireRed.
- [x] Script editor: autocomplete symbol index, script-list discovery,
      insertion into asm pointer lists, object animation tables and expansion
      move-effect structs; edit/duplicate/rename/delete/assign operations.
- [x] Ability window: related battle scripts with an editable script box,
      C reference replacement, and ability creation with optional effect-code
      sharing from a template.
- [x] Validation: master unchanged; expansion and firered structural checks +
      full build (host-gcc harness only for master).
- [x] Tests: 34 passing (`test_core` 13 + `test_profiles` 11 +
      `test_abilities_scripts` 10).
- [x] Renamed the application/package to **pokegenIIIeditor** (CLI, UI, docs).
- [x] README updated.

## 7. Known limitations / next steps

- Expansion constant creation (new type/move/item/dex entry/...) is not
  implemented; `CreatorModel.specs()` returns `{}` and `create()` explains why.
  The same restriction applies to FireRed. Toolbar creation buttons are hidden
  when no specs are available.
- Host-gcc syntax harness runs only for pokeemerald-master
  (expansion/FireRed use the full `make` build).
- FireRed item data is generated from `src/data/items.json`; item creation is
  therefore disabled there.
- Expansion macro-defined form entries (e.g. Arceus forms) are read-only in the
  field editor.
- Trainer creation is not supported in any profile (same as before).
- Trainer UI maps `.party` fields to the existing master-shaped form; IV edits
  set all six IV stats to the chosen value.
- Possible future work: expansion creators, per-stat IV editing, object sprite
  PNG conversion (object assets are currently exposed as raw paths).
- Script insertion does not renumber effect enums; a chosen slot is replaced
  and "(append)" adds a trailing entry. New script definitions go to the same
  asm file as the list (or `data/battle_scripts_1.s` for struct fields).
- Script symbol indexing runs once per project (several seconds on the larger
  checkouts) and only indexes C constants, asm macros and asm labels; local
  script words are still suggested from the current buffer by the UI.
- Ability editing covers names/descriptions plus expansion struct fields; the
  battle behaviour of an ability still lives in C code.
- Ability creation appends a constant at the end so existing ids stay stable.
  "Share effect code" copies `case ABILITY_X:` labels (fall-through) and simple
  `expr == ABILITY_X` comparisons from the template; other bespoke C logic must
  be edited by hand.
- Ability-script association is heuristic: labels named after the ability plus
  `BattleScript_*` references within a window of the ability constant in C
  sources. Deleting a script referenced from C is refused; asm list references
  are replaced with a fallback script so table indices stay stable.
