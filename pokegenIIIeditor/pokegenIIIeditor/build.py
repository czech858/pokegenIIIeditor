"""Building the ROM, creating BPS patches and launching mGBA."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from . import bps
from .project import Project, ProjectError
from .validation import toolchain_available

ROM_CANDIDATES = ("pokeemerald.gba", "pokeemerald_modern.gba")
BASELINE_NAME = ".pokemon_editor_baseline.gba"
EMULATOR_CANDIDATES = (
    "mgba-qt", "mgba", "mgba-sdl",
    "/usr/games/mgba-qt", "/usr/games/mgba", "/usr/local/bin/mgba-qt",
)


def rom_path(project: Project, modern: bool = False) -> Optional[Path]:
    names = ("pokeemerald_modern.gba", "pokeemerald.gba") if modern else ROM_CANDIDATES
    for name in names:
        p = project.root / name
        if p.is_file():
            return p
    return None


def find_emulator() -> Optional[str]:
    for cand in EMULATOR_CANDIDATES:
        if os.path.isabs(cand):
            if Path(cand).is_file():
                return cand
        else:
            found = shutil.which(cand)
            if found:
                return found
    return None


def emulator_info(project: Project) -> dict:
    rom = rom_path(project)
    return {
        "emulator": find_emulator(),
        "rom": str(rom) if rom else None,
        "toolchain": toolchain_available(project),
        "display": bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
                        or os.name != "posix"),
    }


def build(project: Project, jobs: Optional[int] = None, timeout: int = 900,
          modern: bool = False, clean: bool = False) -> dict:
    if not toolchain_available(project):
        return {
            "ok": False,
            "rom": None,
            "log": ("No usable ARM toolchain found.\n"
                    "Install binutils-arm-none-eabi and build agbcc (see INSTALL.md), "
                    "or install arm-none-eabi-gcc for a MODERN=1 build."),
        }
    jobs = jobs or max(1, os.cpu_count() or 1)
    extra = ["MODERN=1"] if modern else []
    log = ""
    try:
        if clean:
            cp = subprocess.run(["make", "clean", *extra], cwd=project.root,
                                capture_output=True, text=True, timeout=timeout)
            log += (cp.stdout or "") + (cp.stderr or "")
            if cp.returncode != 0:
                return {"ok": False, "rom": None, "log": log[-30000:]}
        proc = subprocess.run(
            ["make", f"-j{jobs}", *extra], cwd=project.root, capture_output=True,
            text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "rom": None, "log": log + f"\nmake timed out after {timeout}s"}
    except OSError as exc:
        return {"ok": False, "rom": None, "log": log + f"\ncould not run make: {exc}"}
    log += (proc.stdout or "") + (proc.stderr or "")
    rom = rom_path(project, modern)
    return {
        "ok": proc.returncode == 0 and rom is not None,
        "returncode": proc.returncode,
        "rom": str(rom) if rom else None,
        "log": log[-30000:],
    }


# ---------------------------------------------------------------------------
# BPS patches
# ---------------------------------------------------------------------------

def _looks_like_gba_rom(data: bytes) -> bool:
    return len(data) >= 0xC0 and data[0xB2] == 0x96


def baseline_path(project: Project) -> Path:
    return project.root / BASELINE_NAME


def bps_status(project: Project) -> dict:
    rom = rom_path(project)
    base = baseline_path(project)
    return {
        "baseline": base.is_file(),
        "baseline_size": base.stat().st_size if base.is_file() else None,
        "rom": str(rom) if rom else None,
        "patch": str(project.root / (rom.stem + ".bps")) if rom else None,
    }


def create_bps(project: Project, base_data: Optional[bytes] = None,
               metadata: bytes = b"") -> dict:
    base_path = baseline_path(project)
    if base_data is not None:
        if not _looks_like_gba_rom(base_data):
            raise ProjectError("the base file does not look like a GBA ROM")
        project.write_bytes(BASELINE_NAME, base_data)
    if not base_path.is_file():
        raise ProjectError("no base ROM stored yet; provide one once")
    target = rom_path(project)
    if target is None:
        raise ProjectError("no built ROM found; build the .gba first")
    source = base_path.read_bytes()
    target_data = target.read_bytes()
    patch = bps.encode(source, target_data, metadata)
    out = project.root / (target.stem + ".bps")
    project.write_bytes(out.name, patch)
    return {
        "ok": True,
        "patch": str(out),
        "size": len(patch),
        "source": str(base_path),
        "target": str(target),
        "metadata": metadata.decode("utf-8", "replace"),
    }


def launch_emulator(project: Project, emulator: Optional[str] = None) -> dict:
    rom = rom_path(project)
    if rom is None:
        raise ProjectError("no built ROM found; run a build first")
    emu = emulator or find_emulator()
    if not emu:
        raise ProjectError("mGBA was not found (mgba-qt / mgba)")
    if os.name == "posix" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise ProjectError(
            "no graphical display detected (DISPLAY/WAYLAND_DISPLAY unset); "
            "run the editor from a desktop session or export DISPLAY")
    try:
        proc = subprocess.Popen(
            [emu, str(rom)], cwd=project.root, start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise ProjectError(f"could not start {emu}: {exc}")
    return {"ok": True, "pid": proc.pid, "emulator": emu, "rom": str(rom)}
