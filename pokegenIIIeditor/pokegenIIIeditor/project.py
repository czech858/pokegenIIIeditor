"""Project access, atomic writes and automatic backups.

Every modification the editor makes goes through :meth:`Project.write`, which
first copies the original file into
``<project>/.pokemon_editor_backups/<session>/<relative path>`` and records a
manifest.  A session groups all writes belonging to one user action (for
example "add species FLAREON"), so the whole action can be restored at once.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

BACKUP_DIR_NAME = ".pokemon_editor_backups"

PROFILE_MASTER = "master"
PROFILE_EXPANSION = "expansion"
PROFILE_FIRERED = "firered"
PROFILE_LABELS = {
    PROFILE_MASTER: "pokeemerald (master)",
    PROFILE_EXPANSION: "pokeemerald-expansion",
    PROFILE_FIRERED: "pokefirered (FireRed/LeafGreen)",
}


class ProjectError(RuntimeError):
    pass


def detect_profile(root: str | os.PathLike[str]) -> str:
    """Return ``master``, ``expansion`` or ``firered`` for a poke checkout.

    Expansion keeps its data in JSON/``.party``/split headers; the presence of
    any of those files is the reliable signature.  FireRed/LeafGreen share the
    classic table layout with Emerald but have their own game-specific files.
    """
    root = Path(root)
    if (root / "src" / "data" / "trainers.party").is_file():
        return PROFILE_EXPANSION
    if (root / "src" / "data" / "moves_info.h").is_file():
        return PROFILE_EXPANSION
    if (root / "src" / "data" / "pokemon" / "species_info").is_dir():
        return PROFILE_EXPANSION
    # FireRed/LeafGreen markers.
    if (root / "src" / "data" / "pokemon" / "pokedex_text_fr.h").is_file():
        return PROFILE_FIRERED
    if (root / "include" / "constants" / "quest_log.h").is_file():
        return PROFILE_FIRERED
    config = root / "config.mk"
    if config.is_file():
        try:
            text = config.read_text(errors="ignore")
        except OSError:
            text = ""
        if re.search(r"(BUILD_NAME\s*:?=\s*|GAME_VERSION\s*:?=\s*)(firered|leafgreen)",
                     text, re.I):
            return PROFILE_FIRERED
    return PROFILE_MASTER


def is_project_dir(path: str | os.PathLike[str]) -> bool:
    p = Path(path)
    return (p / "include" / "constants" / "species.h").is_file()


def discover_projects(start: str | os.PathLike[str], max_depth: int = 2) -> list[Path]:
    """Find poke checkouts near ``start`` (itself and up to 2 levels down).

    Only directories whose name starts with ``pokeemerald`` or
    ``pokefirered`` are considered, so this stays cheap even in a large home
    directory.
    """
    start = Path(start).expanduser().resolve()
    found: dict[str, Path] = {}

    def add(p: Path) -> None:
        try:
            rp = p.resolve()
        except OSError:
            return
        if is_project_dir(rp):
            found[str(rp)] = rp

    bases = [start, *start.parents]
    for base in bases:
        if base == Path(base.anchor):
            continue  # never crawl the filesystem root
        add(base)
        depth = max_depth if base in (start, start.parent) else 1
        frontier = [base]
        for _depth in range(depth):
            nxt: list[Path] = []
            for d in frontier:
                try:
                    children = sorted(d.iterdir())
                except OSError:
                    continue
                for child in children:
                    try:
                        if not child.is_dir() or child.name.startswith("."):
                            continue
                    except OSError:
                        continue
                    if child.name.startswith(("pokeemerald", "pokefirered")):
                        add(child)
                    nxt.append(child)
            frontier = nxt
    return sorted(found.values(), key=lambda p: (p.name, str(p)))


def _now_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")


class Project:
    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root).expanduser().resolve()
        if not (self.root / "include" / "constants" / "species.h").is_file():
            raise ProjectError(
                f"{self.root} does not look like a pokeemerald checkout "
                "(missing include/constants/species.h)"
            )
        self.profile = detect_profile(self.root)
        self.backup_root = self.root / BACKUP_DIR_NAME
        self._session_id: Optional[str] = None
        self._session_label: str = ""
        self._session_files: list[str] = []
        self._session_created: list[str] = []

    # ------------------------------------------------------------------ paths
    def path(self, rel: str | os.PathLike[str]) -> Path:
        p = (self.root / rel).resolve()
        try:
            p.relative_to(self.root)
        except ValueError:
            raise ProjectError(f"path escapes project root: {rel}")
        return p

    def exists(self, rel: str) -> bool:
        return self.path(rel).exists()

    def read(self, rel: str) -> str:
        try:
            return self.path(rel).read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            raise ProjectError(f"missing file: {rel}")

    def read_bytes(self, rel: str) -> bytes:
        return self.path(rel).read_bytes()

    # --------------------------------------------------------------- backups
    @contextmanager
    def backup_session(self, label: str) -> Iterator[str]:
        """Group all writes in the block under one restorable backup."""
        if self._session_id is not None:
            # Nested use: keep the outer session.
            yield self._session_id
            return
        self._session_id = _now_id()
        self._session_label = label
        self._session_files = []
        self._session_created = []
        try:
            yield self._session_id
        finally:
            if self._session_files or self._session_created:
                self._write_manifest()
            self._session_id = None
            self._session_label = ""
            self._session_files = []
            self._session_created = []

    def _session_dir(self) -> Path:
        assert self._session_id
        return self.backup_root / self._session_id

    def _backup_file(self, rel: str) -> None:
        if rel in self._session_files:
            return
        src = self.path(rel)
        if not src.is_file():
            return
        dst = self._session_dir() / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        self._session_files.append(rel)

    def _write_manifest(self) -> None:
        d = self._session_dir()
        d.mkdir(parents=True, exist_ok=True)
        manifest = {
            "id": self._session_id,
            "label": self._session_label,
            "date": datetime.now(timezone.utc).isoformat(),
            "files": list(self._session_files),
            "created_files": list(self._session_created),
            "editor": "pokegenIIIeditor",
        }
        (d / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    # ----------------------------------------------------------------- writes
    def write(self, rel: str, text: str) -> None:
        p = self.path(rel)
        old = p.read_text(encoding="utf-8-sig") if p.exists() else None
        if old == text:
            return
        if self._session_id is None:
            with self.backup_session(f"write {rel}"):
                self.write(rel, text)
            return
        existed = p.exists()
        self._backup_file(rel)
        if not existed:
            self._session_created.append(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        # Atomic replace so a crash cannot leave a half-written data file.
        fd, tmp = tempfile.mkstemp(prefix=".pokeedit-", dir=str(p.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            os.replace(tmp, p)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def write_bytes(self, rel: str, data: bytes) -> None:
        p = self.path(rel)
        old = p.read_bytes() if p.exists() else None
        if old == data:
            return
        if self._session_id is None:
            with self.backup_session(f"write {rel}"):
                self.write_bytes(rel, data)
            return
        existed = p.exists()
        self._backup_file(rel)
        if not existed:
            self._session_created.append(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".pokeedit-", dir=str(p.parent))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, p)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # --------------------------------------------------------------- restore
    def list_backups(self) -> list[dict]:
        if not self.backup_root.is_dir():
            return []
        out = []
        for d in sorted(self.backup_root.iterdir(), reverse=True):
            man = d / "manifest.json"
            if not man.is_file():
                continue
            try:
                info = json.loads(man.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            info["path"] = str(d)
            out.append(info)
        return out

    def restore_backup(self, backup_id: str) -> list[str]:
        d = self.backup_root / backup_id
        man = d / "manifest.json"
        if not man.is_file():
            raise ProjectError(f"unknown backup: {backup_id}")
        info = json.loads(man.read_text())
        created = info.get("created_files") or []
        if not isinstance(created, list):
            created = []
        restored = []
        with self.backup_session(f"restore backup {backup_id}"):
            for rel in created:
                p = self.path(rel)
                if p.is_file():
                    p.unlink()
                    restored.append(rel)
                parent = p.parent
                while parent != self.root:
                    try:
                        parent.rmdir()
                    except OSError:
                        break
                    parent = parent.parent
            for rel in info.get("files", []):
                src = d / rel
                if not src.is_file():
                    continue
                raw = src.read_bytes()
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    self.write_bytes(rel, raw)
                else:
                    self.write(rel, text)
                restored.append(rel)
        return restored
