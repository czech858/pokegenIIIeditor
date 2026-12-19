"""Local HTTP server + JSON API + static frontend."""

from __future__ import annotations

import base64
import binascii
import json
import mimetypes
import re
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import build as buildmod
from .abilities import AbilityModel
from .constants import Constants
from .creators import CreatorModel
from .encounters import EncounterModel
from .graphics import SpriteManager
from .items import get_item_detail
from .moves import EvolutionModel, MovePoolModel, get_move_detail
from .maps import MapModel
from .project import (
    PROFILE_LABELS, Project, ProjectError, discover_projects, is_project_dir,
)
from .scripts import ScriptModel
from .species import SpeciesModel
from .trainers import TrainerModel
from .validation import Validator, toolchain_available

WEB_DIR = Path(__file__).parent / "web"
WRITE_LOCK = threading.Lock()


class ApiError(RuntimeError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Api:
    def __init__(self, project: Project):
        self.project = project
        self._cache: dict[str, object] = {}

    def invalidate(self) -> None:
        self._cache.clear()

    def _model(self, key, factory):
        if key not in self._cache:
            self._cache[key] = factory()
        return self._cache[key]

    # Each request reuses models until the next write; parsing the project is
    # comparatively expensive on low-power hardware.
    def constants(self) -> Constants:
        return self._model("constants", lambda: Constants(self.project))

    def species(self) -> SpeciesModel:
        return self._model("species", lambda: SpeciesModel(self.project, self.constants()))

    def encounter_model(self) -> EncounterModel:
        return self._model("encounters",
                           lambda: EncounterModel(self.project, self.constants()))

    def trainer_model(self) -> TrainerModel:
        return self._model("trainers",
                           lambda: TrainerModel(self.project, self.constants()))

    def map_model(self) -> MapModel:
        return self._model("maps", lambda: MapModel(self.project, self.constants()))

    def ability_model(self) -> AbilityModel:
        return self._model("abilities", lambda: AbilityModel(self.project, self.constants()))

    def script_model(self) -> ScriptModel:
        return self._model("scripts", lambda: ScriptModel(self.project, self.constants()))

    # ------------------------------------------------------------- responses
    def project_info(self) -> dict:
        return {
            "path": str(self.project.root),
            "name": self.project.root.name,
            "profile": self.project.profile,
            "profile_label": PROFILE_LABELS.get(self.project.profile, self.project.profile),
        }

    def projects(self) -> dict:
        current = self.project.root
        found = discover_projects(current.parent)
        if current not in found:
            found = sorted([current, *found], key=lambda p: (p.name, str(p)))
        return {
            "projects": [
                {
                    "path": str(p),
                    "name": p.name,
                    "profile": Project(p).profile,
                    "selected": p == current,
                }
                for p in found
            ],
            "current": str(current),
        }

    def switch_project(self, path: str) -> dict:
        if not path:
            raise ApiError("missing project path")
        target = Path(path).expanduser().resolve()
        if target == self.project.root:
            return self.project_info()
        if not is_project_dir(target):
            raise ApiError(f"not a pokeemerald checkout: {target}")
        try:
            project = Project(target)
        except ProjectError as exc:
            raise ApiError(str(exc))
        # The single Api instance is the only source of project data, so every
        # model now reads and writes this checkout exclusively.
        self.project = project
        self.invalidate()
        return self.project_info()

    def bootstrap(self) -> dict:
        m = self.species()
        return {
            "project": str(self.project.root),
            "project_info": self.project_info(),
            "projects": self.projects()["projects"],
            "species": m.summary_list(),
            "egg": m.egg_value,
            "constants": [g.to_json() for g in self.constants().all_groups()],
            "creators": CreatorModel(self.project, self.constants(), m).specs(),
            "emulator": buildmod.emulator_info(self.project),
            "toolchain": toolchain_available(self.project),
            "max_party": 6,
        }

    def get_species(self, const: str) -> dict:
        m = self.species()
        d = m.detail(const)
        out = d.__dict__.copy()
        out["fields"] = d.info
        out["info_fields"] = list(d.info.keys())
        out["assets"] = SpriteManager(self.project, m).assets_for(const)
        out["all_fields"] = [
            "baseHP", "baseAttack", "baseDefense", "baseSpeed", "baseSpAttack",
            "baseSpDefense", "types", "catchRate", "expYield", "evYield_HP",
            "evYield_Attack", "evYield_Defense", "evYield_Speed", "evYield_SpAttack",
            "evYield_SpDefense", "itemCommon", "itemRare", "genderRatio",
            "eggCycles", "friendship", "growthRate", "eggGroups", "abilities",
            "safariZoneFleeRate", "bodyColor", "noFlip",
        ]
        return out

    def update_species(self, const: str, payload: dict) -> dict:
        m = self.species()
        m.update(const, payload)
        return self.get_species(const)

    # ---------------------------------------------------- move pool/evolutions
    def move_pool(self, const: str) -> dict:
        return MovePoolModel(self.project, self.constants(), self.species()).get(const)

    def move_pool_action(self, const: str, payload: dict) -> dict:
        m = MovePoolModel(self.project, self.constants(), self.species())
        kind = payload.get("kind")
        if kind == "level_up":
            m.set_level_up(const, payload.get("rows") or [])
        elif kind == "tmhm":
            m.set_tmhm(const, payload.get("moves") or [])
        elif kind == "tutor":
            m.set_tutor(const, payload.get("moves") or [])
        elif kind == "egg":
            m.set_egg(const, payload.get("moves") or [])
        else:
            raise ApiError(f"unknown move pool kind: {kind}")
        return m.get(const)

    def evolutions(self, const: str) -> dict:
        return EvolutionModel(self.project, self.constants(), self.species()).get(const)

    def move_detail(self, const: str) -> dict:
        return get_move_detail(self.project, self.constants(), const)

    def item_detail(self, const: str) -> dict:
        return get_item_detail(self.project, self.constants(), const)

    def evolution_action(self, const: str, payload: dict) -> dict:
        m = EvolutionModel(self.project, self.constants(), self.species())
        return m.set_slot(const, int(payload.get("slot", -1)),
                          payload.get("method") or "EVO_NONE",
                          payload.get("param") or "0",
                          payload.get("target") or "SPECIES_NONE")

    def create_constant(self, group: str, payload: dict) -> dict:
        return CreatorModel(self.project, self.constants(), self.species()).create(group, payload)

    # -------------------------------------------------------- build/emulator
    def build_rom(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        return buildmod.build(
            self.project,
            jobs=int(payload["jobs"]) if payload.get("jobs") else None,
            modern=bool(payload.get("modern")),
            clean=bool(payload.get("clean")),
        )

    def bps_status(self) -> dict:
        return buildmod.bps_status(self.project)

    def create_bps(self, payload: dict) -> dict:
        base = None
        if payload.get("base_rom"):
            try:
                base = base64.b64decode(payload["base_rom"], validate=True)
            except (binascii.Error, ValueError):
                raise ApiError("base ROM is not valid base64")
        metadata = (payload.get("metadata") or "").encode("utf-8")[:100]
        return buildmod.create_bps(self.project, base, metadata)

    def launch_emulator(self) -> dict:
        return buildmod.launch_emulator(self.project)

    def emulator_info(self) -> dict:
        return buildmod.emulator_info(self.project)

    def add_species(self, payload: dict) -> dict:
        m = self.species()
        created = m.add(payload)
        return created

    def sprites(self, const: str) -> dict:
        sm = SpriteManager(self.project, self.species())
        return sm.assets_for(const)

    def sprite_bytes(self, const: str, asset: str):
        sm = SpriteManager(self.project, self.species())
        path, data = sm.read_asset(const, asset)
        return path, data

    def save_sprite(self, const: str, asset: str, payload: dict) -> dict:
        sm = SpriteManager(self.project, self.species())
        if "data" not in payload:
            raise ApiError("missing 'data' (base64)")
        return sm.save_asset_base64(const, asset, payload["data"])

    def copy_sprites(self, const: str, payload: dict) -> dict:
        sm = SpriteManager(self.project, self.species())
        source = payload.get("from")
        if not source:
            raise ApiError("missing 'from'")
        return {"written": sm.copy_from(const, source)}

    # ------------------------------------------------------------ encounters
    def encounters(self) -> dict:
        return {"groups": self.encounter_model().list_groups()}

    def encounter(self, gi: int, ei: int) -> dict:
        return self.encounter_model().encounter(gi, ei)

    def encounter_action(self, gi: int, ei: int, payload: dict) -> dict:
        m = self.encounter_model()
        action = payload.get("action", "slot")
        mtype = payload.get("type")
        if action == "slot":
            return m.update_slot(gi, ei, mtype, int(payload.get("slot", -1)),
                                 payload.get("species"),
                                 payload.get("min_level"), payload.get("max_level"))
        if action == "add":
            return m.add_slot(gi, ei, mtype, payload.get("species"),
                              payload.get("min_level", 1), payload.get("max_level", 1),
                              payload.get("slot"))
        if action == "rate":
            return m.set_rate(gi, ei, mtype, payload.get("rate"))
        raise ApiError(f"unknown encounter action: {action}")

    # -------------------------------------------------------------- trainers
    def trainers(self) -> dict:
        return {"trainers": self.trainer_model().list()}
    def trainer(self, const: str) -> dict:
        return self.trainer_model().detail(const)

    def trainer_action(self, const: str, payload: dict) -> dict:
        m = self.trainer_model()
        action = payload.get("action", "update")
        if action == "update":
            return m.update_trainer(const, payload.get("fields") or {})
        if action == "add_mon":
            return m.add_mon(const, payload.get("mon") or {})
        if action == "update_mon":
            return m.update_mon(const, int(payload.get("index", -1)), payload.get("fields") or {})
        if action == "remove_mon":
            return m.remove_mon(const, int(payload.get("index", -1)))
        raise ApiError(f"unknown trainer action: {action}")

    # ------------------------------------------------------------------ maps
    def maps(self) -> dict:
        m = self.map_model()
        return {"maps": m.list_maps(), "routes": m.routes()}

    def map_detail(self, directory: str) -> dict:
        return self.map_model().detail(directory)

    def map_action(self, directory: str, payload: dict) -> dict:
        return self.map_model().action(directory, payload)

    def object_assets(self, gfx: str) -> dict:
        return self.map_model().object_assets(gfx)

    # -------------------------------------------------------------- abilities
    def abilities(self) -> dict:
        return {"abilities": self.ability_model().summary_list()}

    def ability(self, const: str) -> dict:
        return self.ability_model().detail(const)

    def ability_action(self, const: str, payload: dict) -> dict:
        return self.ability_model().update(const, payload)

    def create_ability(self, payload: dict) -> dict:
        return self.ability_model().create(payload)

    def ability_effects(self, const: str) -> dict:
        return {"sites": self.ability_model().effect_sites(const)}

    def ability_scripts(self, const: str) -> dict:
        fields = self.ability_model().detail(const).get("fields", {})
        extras = [str(v).strip() for k, v in fields.items()
                  if "script" in k.lower()
                  and re.fullmatch(r"[A-Za-z_]\w*", str(v).strip() or "")]
        return self.script_model().ability_scripts(const, extras)

    # ---------------------------------------------------------------- scripts
    def scripts(self) -> dict:
        m = self.script_model()
        return {"symbols": m.symbols(), "lists": m.lists()}

    def script_detail(self, list_id: str) -> dict:
        return self.script_model().list_detail(list_id)

    def script_insert(self, payload: dict) -> dict:
        list_id = payload.get("list") or ""
        index = payload.get("index")
        if index in ("", None):
            index = None
        else:
            index = int(index)
        return self.script_model().insert(
            list_id, index, payload.get("text") or "", payload.get("label") or None)

    def script_save(self, payload: dict) -> dict:
        return self.script_model().save_script(payload.get("label") or "",
                                               payload.get("body") or "")

    def script_rename(self, payload: dict) -> dict:
        return self.script_model().rename_script(payload.get("label") or "",
                                                 payload.get("new_label") or "")

    def script_duplicate(self, payload: dict) -> dict:
        index = payload.get("index")
        return self.script_model().duplicate_script(
            payload.get("label") or "", payload.get("new_label") or None,
            payload.get("list") or None,
            None if index in ("", None) else int(index))

    def script_delete(self, payload: dict) -> dict:
        return self.script_model().delete_script(payload.get("label") or "")

    def script_assign(self, payload: dict) -> dict:
        index = payload.get("index")
        return self.script_model().assign(
            payload.get("list") or "", None if index in ("", None) else int(index),
            payload.get("label") or "")

    def script_replace_ref(self, payload: dict) -> dict:
        return self.script_model().replace_reference(
            payload.get("file") or "", int(payload.get("start", -1)),
            int(payload.get("end", -1)), payload.get("old") or "",
            payload.get("new") or "")

    # ------------------------------------------------------------ validation
    def validate(self, payload: dict) -> dict:
        v = Validator(self.project)
        return v.run(syntax=payload.get("syntax", True), build=bool(payload.get("build")))

    # --------------------------------------------------------------- backups
    def backups(self) -> dict:
        return {"backups": self.project.list_backups()}

    def restore(self, backup_id: str) -> dict:
        return {"restored": self.project.restore_backup(backup_id)}


class Handler(BaseHTTPRequestHandler):
    api: Api
    server_version = "pokegenIIIeditor/0.1"

    # ------------------------------------------------------------- plumbing
    def log_message(self, fmt: str, *args) -> None:  # quieter default logging
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status: int = 200) -> None:
        self._send(status, json.dumps(obj, default=str).encode(), "application/json")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 64 * 1024 * 1024:
            raise ApiError("request too large", 413)
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError("invalid JSON body")

    def _dispatch(self, fn) -> None:
        try:
            fn()
        except ApiError as exc:
            self._json({"error": str(exc)}, exc.status)
        except ProjectError as exc:
            self._json({"error": str(exc)}, 400)
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001 - API must not crash the server
            traceback.print_exc()
            self._json({"error": f"internal error: {exc}"}, 500)

    # ------------------------------------------------------------------ GET
    def do_GET(self) -> None:  # noqa: N802
        self._dispatch(self._get)

    def _get(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        if path in ("/", "/index.html"):
            data = (WEB_DIR / "index.html").read_bytes()
            return self._send(200, data, "text/html; charset=utf-8")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        m = re.fullmatch(r"/api/bootstrap", path)
        if m:
            return self._json(self.api.bootstrap())
        m = re.fullmatch(r"/api/projects", path)
        if m:
            return self._json(self.api.projects())
        m = re.fullmatch(r"/api/project", path)
        if m:
            return self._json(self.api.project_info())
        m = re.fullmatch(r"/api/species/([A-Za-z0-9_]+)", path)
        if m:
            return self._json(self.api.get_species(m.group(1)))
        m = re.fullmatch(r"/api/species/([A-Za-z0-9_]+)/moves", path)
        if m:
            return self._json(self.api.move_pool(m.group(1)))
        m = re.fullmatch(r"/api/species/([A-Za-z0-9_]+)/evolutions", path)
        if m:
            return self._json(self.api.evolutions(m.group(1)))
        m = re.fullmatch(r"/api/moves/([A-Za-z0-9_]+)", path)
        if m:
            return self._json(self.api.move_detail(m.group(1)))
        m = re.fullmatch(r"/api/items/([A-Za-z0-9_]+)", path)
        if m:
            return self._json(self.api.item_detail(m.group(1)))
        m = re.fullmatch(r"/api/emulator", path)
        if m:
            return self._json(self.api.emulator_info())
        m = re.fullmatch(r"/api/bps", path)
        if m:
            return self._json(self.api.bps_status())
        m = re.fullmatch(r"/api/sprite/([A-Za-z0-9_]+)/([a-z_]+)", path)
        if m:
            _rel, data = self.api.sprite_bytes(m.group(1), m.group(2))
            ctype = "image/png" if data.startswith(b"\x89PNG") else "text/plain; charset=utf-8"
            return self._send(200, data, ctype)
        m = re.fullmatch(r"/api/encounters", path)
        if m:
            return self._json(self.api.encounters())
        m = re.fullmatch(r"/api/encounters/(\d+)/(\d+)", path)
        if m:
            return self._json(self.api.encounter(int(m.group(1)), int(m.group(2))))
        m = re.fullmatch(r"/api/trainers", path)
        if m:
            return self._json(self.api.trainers())
        m = re.fullmatch(r"/api/trainers/([A-Za-z0-9_]+)", path)
        if m:
            return self._json(self.api.trainer(m.group(1)))
        m = re.fullmatch(r"/api/maps", path)
        if m:
            return self._json(self.api.maps())
        m = re.fullmatch(r"/api/maps/([A-Za-z0-9_]+)", path)
        if m:
            return self._json(self.api.map_detail(m.group(1)))
        m = re.fullmatch(r"/api/object_assets/([A-Za-z0-9_]+)", path)
        if m:
            return self._json(self.api.object_assets(m.group(1)))
        m = re.fullmatch(r"/api/abilities", path)
        if m:
            return self._json(self.api.abilities())
        m = re.fullmatch(r"/api/abilities/([A-Za-z0-9_]+)", path)
        if m:
            return self._json(self.api.ability(m.group(1)))
        m = re.fullmatch(r"/api/abilities/([A-Za-z0-9_]+)/scripts", path)
        if m:
            return self._json(self.api.ability_scripts(m.group(1)))
        m = re.fullmatch(r"/api/abilities/([A-Za-z0-9_]+)/effects", path)
        if m:
            return self._json(self.api.ability_effects(m.group(1)))
        m = re.fullmatch(r"/api/scripts", path)
        if m:
            return self._json(self.api.scripts())
        m = re.fullmatch(r"/api/scripts/detail", path)
        if m:
            return self._json(self.api.script_detail(query.get("list", [""])[0]))
        m = re.fullmatch(r"/api/backups", path)
        if m:
            return self._json(self.api.backups())
        raise ApiError(f"not found: {path}", 404)

    def _static(self, rel: str) -> None:
        p = (WEB_DIR / rel).resolve()
        try:
            p.relative_to(WEB_DIR.resolve())
        except ValueError:
            raise ApiError("forbidden", 403)
        if not p.is_file():
            raise ApiError("not found", 404)
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        self._send(200, p.read_bytes(), ctype)

    # ----------------------------------------------------------------- POST
    def do_POST(self) -> None:  # noqa: N802
        self._dispatch(self._post)

    def _post(self) -> None:
        path = unquote(urlparse(self.path).path)
        payload = self._read_json()
        with WRITE_LOCK:
            try:
                result = self._route_post(path, payload)
            finally:
                self.api.invalidate()
        self._json(result)

    def _route_post(self, path: str, payload: dict):
        m = re.fullmatch(r"/api/project", path)
        if m:
            return self.api.switch_project(payload.get("path", ""))
        m = re.fullmatch(r"/api/species", path)
        if m:
            return self.api.add_species(payload)
        m = re.fullmatch(r"/api/species/([A-Za-z0-9_]+)", path)
        if m:
            return self.api.update_species(m.group(1), payload)
        m = re.fullmatch(r"/api/species/([A-Za-z0-9_]+)/moves", path)
        if m:
            return self.api.move_pool_action(m.group(1), payload)
        m = re.fullmatch(r"/api/species/([A-Za-z0-9_]+)/evolutions", path)
        if m:
            return self.api.evolution_action(m.group(1), payload)
        m = re.fullmatch(r"/api/constants/([a-z_]+)", path)
        if m:
            return self.api.create_constant(m.group(1), payload)
        m = re.fullmatch(r"/api/build", path)
        if m:
            return self.api.build_rom(payload)
        m = re.fullmatch(r"/api/bps", path)
        if m:
            return self.api.create_bps(payload)
        m = re.fullmatch(r"/api/emulator/launch", path)
        if m:
            return self.api.launch_emulator()
        m = re.fullmatch(r"/api/sprite/([A-Za-z0-9_]+)/([a-z_]+)", path)
        if m:
            return self.api.save_sprite(m.group(1), m.group(2), payload)
        m = re.fullmatch(r"/api/sprite/([A-Za-z0-9_]+)/copy", path)
        if m:
            return self.api.copy_sprites(m.group(1), payload)
        m = re.fullmatch(r"/api/encounters/(\d+)/(\d+)", path)
        if m:
            return self.api.encounter_action(int(m.group(1)), int(m.group(2)), payload)
        m = re.fullmatch(r"/api/trainers/([A-Za-z0-9_]+)", path)
        if m:
            return self.api.trainer_action(m.group(1), payload)
        m = re.fullmatch(r"/api/maps/([A-Za-z0-9_]+)", path)
        if m:
            return self.api.map_action(m.group(1), payload)
        m = re.fullmatch(r"/api/abilities/([A-Za-z0-9_]+)", path)
        if m:
            return self.api.ability_action(m.group(1), payload)
        m = re.fullmatch(r"/api/abilities", path)
        if m:
            return self.api.create_ability(payload)
        m = re.fullmatch(r"/api/scripts/insert", path)
        if m:
            return self.api.script_insert(payload)
        m = re.fullmatch(r"/api/scripts/save", path)
        if m:
            return self.api.script_save(payload)
        m = re.fullmatch(r"/api/scripts/rename", path)
        if m:
            return self.api.script_rename(payload)
        m = re.fullmatch(r"/api/scripts/duplicate", path)
        if m:
            return self.api.script_duplicate(payload)
        m = re.fullmatch(r"/api/scripts/delete", path)
        if m:
            return self.api.script_delete(payload)
        m = re.fullmatch(r"/api/scripts/assign", path)
        if m:
            return self.api.script_assign(payload)
        m = re.fullmatch(r"/api/scripts/replace_ref", path)
        if m:
            return self.api.script_replace_ref(payload)
        m = re.fullmatch(r"/api/validate", path)
        if m:
            return self.api.validate(payload)
        m = re.fullmatch(r"/api/backups/([0-9a-zA-Z\-]+)/restore", path)
        if m:
            return self.api.restore(m.group(1))
        raise ApiError(f"not found: {path}", 404)


def make_server(project: Project, host: str = "127.0.0.1", port: int = 8000,
                verbose: bool = False) -> ThreadingHTTPServer:
    api = Api(project)
    handler = type("BoundHandler", (Handler,), {"api": api})
    server = ThreadingHTTPServer((host, port), handler)
    server.verbose = verbose  # type: ignore[attr-defined]
    return server
