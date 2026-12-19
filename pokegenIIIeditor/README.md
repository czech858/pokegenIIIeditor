# pokegenIIIeditor

A local, browser-based editor for Pokémon in a
[`pokeemerald`](https://github.com/pret/pokeemerald) or
[`pokefirered`](https://github.com/pret/pokefirered) decompilation checkout.
It supports **pokeemerald-master**, **pokeemerald-expansion** and
**pokefirered-master** (FireRed/LeafGreen), and can be pointed at whichever
codebase you want to edit. It can add or edit a Pokémon, link sprite files,
change every field of the species data, edit maps/routes and their object
events, and put Pokémon into wild encounter lists and trainer parties.

No third-party packages are needed: the backend is Python 3 (standard library
only) and the frontend is plain HTML/CSS/JavaScript.

## Requirements

- Python 3.10 or newer
- A pokeemerald, pokeemerald-expansion or pokefirered checkout
  (defaults to the first checkout found near the working directory)
- For building: `make`, a host C compiler, ARM binutils, libpng headers, git
  and agbcc
- For testing: mGBA (`mgba-qt`, `mgba` or `mgba-sdl`)

The editor itself is pure Python and works on any Linux distribution (and on
macOS/Windows). `run.py` checks the build/emulation dependencies at startup;
when something is missing it prints the platform-specific install command and
can install it for you:

```bash
python3 run.py --check-deps      # report only, exit 0/1
python3 run.py --install-deps    # install missing packages + agbcc
```

Installation uses the native package manager (`apt`, `dnf`, `pacman`,
`zypper`, `apk`, `xbps-install`, `emerge` or `eopkg`) with `sudo`, and clones
and builds agbcc from https://github.com/pret/agbcc into the project when
needed. In interactive terminals the launcher asks before installing; pass
`--install-deps` to skip the question or `--skip-deps` to skip the check.

It runs on Linux, macOS and Windows; package auto-installation is Linux-only.

## Run

```bash
cd pokemon_editor
python3 run.py --project ../pokeemerald-master --open
# expansion checkout:
python3 run.py --project ../pokeemerald-expansion-master --open
# FireRed/LeafGreen checkout:
python3 run.py --project ../pokefirered-master --open
# or: python3 -m pokegenIIIeditor --project ../pokeemerald-master --port 8000
```

If `--project` is omitted, the launcher looks for `pokeemerald*` and
`pokefirered*` checkouts near the working directory. With several candidates it
asks which one to use (interactive terminal) and the web UI also shows a
**Select codebase** dialog at startup. The chosen checkout is the only one the
editor reads or writes.

Then open <http://127.0.0.1:8000/>. Use `--host 0.0.0.0` if you want to reach
the editor from another device on your network (there is no authentication;
only do this on a trusted network).

## What you can do

### Codebase selection
- The startup dialog (and the **⇄ Codebase** toolbar button) lists every
  `pokeemerald*`/`pokefirered*` checkout found nearby, with its profile
  (`pokeemerald (master)`, `pokeemerald-expansion` or
  `pokefirered (FireRed/LeafGreen)`).
- Switching codebases replaces the server's active project; every model, cache
  and write then targets only that checkout (paths are confined to its root).

### Toolbar
- **＋ New Move / ＋ New Item** open the same rich creation dialogs as the
  in-editor ＋ buttons, from anywhere.
- **Compile** menu: choose MODERN build / clean build / job count, then build
  a full `.gba` ROM or a `.bps` patch, or launch the ROM in mGBA.
- A `.bps` patch is diffed against a base ROM that you provide once; it is
  remembered in `.pokemon_editor_baseline.gba` inside the project.

### Pokémon tab
- Browse/search every species.
- Edit all species fields: base stats, types, abilities, items, catch rate,
  exp yield, EV yields, gender ratio, egg cycles, friendship, growth rate, egg
  groups, safari flee rate, body colour and no-flip.
- Edit the display name, National/Hoenn Dex mapping and cry id.
- Replace the front, animated front, back, icon and footprint PNGs and the
  normal/shiny palettes, or copy the whole sprite set from another species.
- Edit **evolutions** (method, level/item parameter, target species) in up to
  five slots per Pokémon.
- Edit the **move pool**: level-up moves (forks a shared learnset
  automatically), TM/HM compatibility, tutor moves and egg moves.
- **Add** a Pokémon: it is inserted before `SPECIES_EGG`, cloned from a
  template species (data, learnsets, TMs/tutors, cry, animations, sprites),
  and then fully editable.
- Every dropdown has a **＋** button that creates a new entry with its
  related engine data (type, ability, item, move, growth rate, egg group,
  body colour, National Dex entry, Hoenn Dex entry).
- The **move creator** edits every `BattleMove` field (effect, power, type,
  accuracy, PP, secondary chance, target, priority, flags), contest
  effect/category, description and animation; it can also create a **TM**
  for the move (new TM item, TM list entry, icon, bag data) and add the
  move to the **tutor list**.
- The **item creator** clones a template item and exposes its name,
  description, price, bag pocket, use type, hold effect, battle usage and
  function fields; its icon and held-item effect are carried over too.

### Encounters tab
- Pick an encounter group and map.
- Change the species and level range of any slot, change the encounter rate,
  or add a species to a free/replaced slot.

### Trainers tab
- Search trainers and edit their metadata (name, class, picture, music, AI
  flags, items, double battle).
- Edit every party slot (species, level, IV, held item, moves), add a Pokémon
  to a party (max 6) or remove one.
- Works for pokeemerald's `trainers.h`/`trainer_parties.h` and for
  pokeemerald-expansion's Showdown-style `src/data/trainers.party` (plus
  `trainers_frlg.party` and `battle_partners.party`).

### Abilities tab
- Browse/search every ability and create a new one (＋ Add): a new constant is
  appended after the existing abilities (ids stay stable), with its title,
  description and data entry cloned from a template. For
  pokeemerald-expansion the `gAbilitiesInfo` entry is added; for classic
  layouts the name/description tables and `ABILITIES_COUNT` are updated.
- The "share the template's effect code" option also duplicates the template's
  C dispatch points (`case ABILITY_X:` labels and `== ABILITY_X` conditions).
- Edit the ability name/description and, for pokeemerald-expansion, the
  `gAbilitiesInfo` fields such as `aiRating` and boolean ability flags.
- The ability window lists the battle scripts associated with the selected
  ability (from C references and script label names). You can view/edit the
  script body and title, save, duplicate, rename or delete it, assign it to a
  script list, and replace the exact C `BattleScript_*` reference an ability
  uses.

### Scripts tab
- A script editor with autocomplete while typing: constants, variables
  (`VAR_*`, `FLAG_*`, `SPECIAL_*`, ...), event/battle/movement commands, macros
  and script labels, all indexed from the selected codebase.
- Choose a script list and a slot, then insert the script:
  - assembly pointer lists such as `gBattleScriptsForMoveEffects`,
    `gBattlescriptsForUsingItem`, `gBattlescriptsForBallThrow` and any
    ability/other script list in the project,
  - object effect animation tables (`sAnimTable_*`),
  - pokeemerald-expansion move effects (`gBattleMoveEffects`).
- Existing scripts can be edited, duplicated, renamed and deleted; assigning a
  script puts it into a chosen list slot (or appends it).
- Inserting creates a new labelled script (or replaces the chosen slot) and
  writes it through the normal backup/atomic-write path.

### Maps & Routes tab
- Browse every map, or filter to routes.
- Edit map metadata (name, music, weather, map type, region, ...), connections,
  and object events (graphics, x/y, elevation, movement, trainer type/sight,
  script, flag).
- Add or remove object events and connections. Object graphics ids come from
  `include/constants/event_objects.h`; the resolved graphics-info symbol and
  raw image/palette paths are available from `/api/object_assets/<gfx>`.

### Validate tab
1. Structural checks (constants, duplicate entries, missing graphics,
   referenced files, encounter slots, trainer parties, ...).
2. C syntax checks of the real translation units with the host `gcc`
   (14 units, including `src/pokemon.c`, `src/data.c`, battle/type/item/move
   data, party menu and daycare).
3. Optional full `make` when a toolchain is installed.
4. **Build & test**: builds the ROM and launches it in mGBA when available.

For pokeemerald-expansion the structural checks focus on file integrity
(graphics paths, party data, encounter slots) because many fields are C macros
resolved at build time; the host-`gcc` syntax harness is master-specific, so use
the full build for expansion. FireRed keeps the full master structural checks
(its tables share Emerald's layout) but also relies on the full build for C
syntax. Wild encounters and the build/backup flow work the same for all
layouts.

Every write is backed up first in
`<project>/.pokemon_editor_backups/<session>/` with a manifest; the Validate
tab can restore a whole session (created files and directories included).

## Expansion support

pokeemerald-expansion stores data differently; the editor uses the same UI but
profile-specific backends:

- **Species**: reads `src/data/pokemon/species_info.h` and its
  `species_info/gen_*_families.h` split files (struct entries and macro forms),
  edits fields in place, and reads/writes the inline `.speciesName`,
  `.natDexNum`, `.cryId`, `.levelUpLearnset`, `.teachableLearnset`,
  `.eggMoveLearnset` and `.evolutions` values. New species are inserted before
  `SPECIES_CUSTOM_END` and cloned with their graphics definitions/assets.
- **Sprites**: `.frontPic`/`.backPic`/`.palette`/`.shinyPalette`/`.iconSprite`
  are resolved through `src/data/graphics/pokemon.h` to the source PNG/PAL
  files under `graphics/pokemon/<slug>/`; the same upload/copy UI applies
  (the front sheet is the 64×128 `anim_front.png`).
- **Moves/items**: `src/data/moves_info.h` (`gMovesInfo`) and
  `src/data/items.h` (`gItemsInfo`).
- **Move pool**: level-up arrays in `src/data/pokemon/level_up_learnsets/`,
  TM/tutor moves in `src/data/pokemon/all_learnables.json`, egg moves in
  `src/data/pokemon/egg_moves.h`.
- **Trainers**: `src/data/trainers.party` and friends.
- **Maps/routes/objects**: `data/maps/*/map.json`, `data/maps/map_groups.json`
  and `data/layouts/layouts.json`.

## FireRed/LeafGreen support

pokefirered shares the classic C table layout with Emerald, so the master
editors are reused with a `firered` profile:

- **Species**: `src/data/pokemon/species_info.h`, `include/constants/species.h`
  (`SPECIES_EGG` is a plain `#define`), `src/data/text/species_names.h`,
  `src/data/pokemon_graphics/*` and `src/data/graphics/pokemon.h`.
  Graphics headers name build artifacts (`front.4bpp.lz`, `normal.gbapal.lz`);
  the editor maps those back to the checked-in `front.png` / `normal.pal`
  sources (including form subdirectories such as `castform/normal/`).
- **Sprites**: front/back/icon/footprint and normal/shiny palettes; FireRed has
  one 64×64 `front.png` (no still-front or animation tables).
- **Add species**: inserts before the current `SPECIES_EGG` value, clones the
  template's sprites and graphics, and writes the `INCBIN_*` definitions into
  `src/data/graphics/pokemon.h` (the master `anim_mon_front_pics.c` file does
  not exist in FireRed).
- **Move pool**: level-up/egg/evolution via the master tables, TM/HM via
  `sTMHMLearnsets[][2]` (`src/data/pokemon/tmhm_learnsets.h`) and tutors via
  `sTutorLearnsets[]` (`src/data/pokemon/tutor_learnsets.h`).
- **Trainers**: the same `src/data/trainers.h` + `trainer_parties.h` editors.
- **Maps/routes/objects**: the same JSON map editor.

## Adding a Pokémon: what changes

A new species gets the current `SPECIES_EGG` id and `SPECIES_EGG` (plus the
relative Unown form ids) shifts by one. The editor updates:

- `include/constants/species.h`
- `src/data/pokemon/species_info.h`
- `src/data/text/species_names.h`
- `include/graphics.h`, `src/data/graphics/pokemon.h`,
  `src/anim_mon_front_pics.c`
- `src/data/pokemon_graphics/*` tables (front, still front, back, palettes,
  footprint, animations, coordinates, elevation, unknown)
- `src/pokemon_icon.c`
- `src/pokemon.c` (dex mappings, front-animation id, animation delay)
- `src/pokemon_animation.c` (back animation)
- `src/data/pokemon/level_up_learnset_pointers.h`, TM/tutor learnsets
- `src/data/pokemon/cry_ids.h`
- new files under `graphics/pokemon/<slug>/`

## Known limitations

- A new species reuses its template's National/Hoenn Dex number (like an
  alternate form), so it shares that Pokédex entry and seen/caught flags,
  unless you create a new dex entry with the ＋ button.
- Evolutions and egg moves are not generated automatically for a new species
  (empty defaults), but they can be edited in the editor afterwards.
- New entries created from a dropdown are engine-complete but intentionally
  conservative: a new type has neutral matchups, a new ability has no battle
  effect, a new item has no field/battle effect, and a new move clones the
  template's effect and animation. Their data is fully wired into the tables
  so the ROM compiles; add bespoke behaviour in the C code.
- Trainer creation is not supported; you add Pokémon to existing trainers.
  A new trainer would also need to be placed on a map to be reachable.
- A full ROM build needs the toolchain from INSTALL.md (agbcc or
  arm-none-eabi-gcc); without it the editor validates everything it can with
  the host compiler. mGBA launching needs a built ROM and a graphical display.
- For pokeemerald-expansion and pokefirered, creating brand-new constants
  (new type, move, item, dex entry, ...) from dropdowns is not implemented yet;
  editing existing entries is. The host-gcc syntax harness is only wired for
  pokeemerald-master (use the full build elsewhere). Trainer creation is still
  not supported in any profile.
- Script insertion does not renumber effect enums: choosing a slot replaces
  that slot's script reference, while "(append)" adds a trailing entry. New
  script definitions are appended to the same assembly file as the list (or to
  `data/battle_scripts_1.s` for struct fields). Symbol indexing runs once per
  project and may take a few seconds on large checkouts.
- Ability-to-script association is heuristic (label names plus nearby
  `BattleScript_*` references in C). Deleting a script that is still referenced
  from C is refused; references in script lists are replaced with a fallback so
  enum-indexed tables keep their indices.
- Expansion form entries defined by macros (for example
  `[SPECIES_ARCEUS_FIRE] = ARCEUS_SPECIES_INFO(...)`) are listed and can be
  inspected, but field-by-field editing requires the macro to be expanded into a
  struct first.

## Layout

```
pokemon_editor/
├── run.py                  launcher
├── README.md
└── pokegenIIIeditor/
    ├── __main__.py         CLI
    ├── project.py          project paths, atomic writes, backups
    ├── cparse.py           C table/struct parsing helpers
    ├── constants.py        constant headers → dropdowns
    ├── creators.py         create new constant entries + related data
    ├── species.py          species model, edit + add
    ├── moves.py            move pool + evolution editing
    ├── items.py            item data parsing
    ├── graphics.py         sprite asset validation/storage
    ├── pngtool.py          pure-Python PNG reader/writer
    ├── encounters.py       wild_encounters.json editing
    ├── trainers.py         trainers.h / trainer_parties.h editing
    ├── maps.py             map.json / object events / routes
    ├── abilities.py        ability names, descriptions and fields
    ├── scripts.py          symbol index, script lists, script insertion
    ├── expansion_species.py  expansion species model (split headers)
    ├── expansion_moves.py    expansion moves, items, move pool, evolutions
    ├── expansion_trainers.py expansion .party trainer editing
    ├── firered.py          FireRed/LeafGreen specifics (sprites, add, TM/tutor)
    ├── build.py            make, BPS patches, mGBA launch
    ├── bps.py              BPS patch encoder/decoder
    ├── validation.py       structural + gcc checks, make
    ├── server.py           HTTP server / JSON API
    └── web/                index.html, app.js, style.css

tests/
├── test_core.py            unit tests: python3 -m unittest discover -s tests -v
└── test_profiles.py        profile detection + expansion models
```
