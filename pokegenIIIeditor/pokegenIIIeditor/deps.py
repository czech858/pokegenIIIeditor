"""Dependency detection/installation for the editor, pokeemerald builds and mGBA.

The editor itself only needs Python 3.10+.  Building pokeemerald needs a host
C compiler, make, the ARM binutils, libpng, git and agbcc; playing the result
needs mGBA.  Package names differ per distribution, so each dependency maps to
a package per package manager.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .build import find_emulator
from .project import Project

AGBCC_REPO = "https://github.com/pret/agbcc"


@dataclass
class Dependency:
    key: str
    label: str
    ok: bool
    detail: str = ""
    required: bool = False
    packages: dict[str, list[str]] = field(default_factory=dict)
    install_hint: str = ""

    def package_list(self, manager: str) -> list[str]:
        if manager in self.packages:
            return list(self.packages[manager])
        return list(self.packages.get("any", []))


@dataclass
class PackageManager:
    id: str
    label: str
    install: list[str]
    update: Optional[list[str]] = None


MANAGERS = {
    "apt": PackageManager("apt", "Debian/Ubuntu (apt)", ["apt-get", "install", "-y"],
                          ["apt-get", "update"]),
    "dnf": PackageManager("dnf", "Fedora/RHEL (dnf)", ["dnf", "install", "-y"]),
    "yum": PackageManager("yum", "older RHEL (yum)", ["yum", "install", "-y"]),
    "pacman": PackageManager("pacman", "Arch/Manjaro (pacman)",
                             ["pacman", "-S", "--noconfirm", "--needed"]),
    "zypper": PackageManager("zypper", "openSUSE (zypper)",
                             ["zypper", "--non-interactive", "install"]),
    "apk": PackageManager("apk", "Alpine (apk)", ["apk", "add"]),
    "xbps-install": PackageManager("xbps-install", "Void Linux (xbps)",
                                   ["xbps-install", "-y"]),
    "emerge": PackageManager("emerge", "Gentoo (emerge)", ["emerge", "--ask=n"]),
    "eopkg": PackageManager("eopkg", "Solus (eopkg)", ["eopkg", "install", "-y"]),
}


def detect_package_manager() -> Optional[PackageManager]:
    """Pick the first available native package manager."""
    order = ["apt", "dnf", "yum", "pacman", "zypper", "apk", "xbps-install", "emerge", "eopkg"]
    for key in order:
        if shutil.which(key):
            return MANAGERS[key]
    return None


def _which(*names: str) -> Optional[str]:
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def _has_libpng() -> bool:
    for base in ("/usr/include", "/usr/local/include", "/opt/homebrew/include"):
        if (Path(base) / "png.h").is_file():
            return True
    pkg = shutil.which("pkg-config")
    if pkg:
        try:
            return subprocess.run([pkg, "--exists", "libpng"],
                                  stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL).returncode == 0
        except OSError:
            return False
    return False


def _version(cmd: list[str]) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return (out.stdout or out.stderr).splitlines()[0].strip()
    except Exception:
        return ""


def check_dependencies(project: Optional[Project] = None) -> list[Dependency]:
    deps: list[Dependency] = []

    py_ok = sys.version_info >= (3, 10)
    deps.append(Dependency(
        "python", "Python 3.10+", py_ok,
        platform.python_version(), required=True,
        install_hint="install a newer Python 3 (python3) with your package manager"))

    make = _which("make")
    deps.append(Dependency(
        "make", "make", bool(make), make or "", required=False,
        packages={"any": ["make"]}))

    cc = _which("gcc", "cc", "clang")
    deps.append(Dependency(
        "host_cc", "host C compiler", bool(cc), cc or "", required=False,
        packages={
            "apt": ["build-essential"],
            "dnf": ["gcc", "gcc-c++", "make"],
            "yum": ["gcc", "gcc-c++", "make"],
            "pacman": ["base-devel"],
            "zypper": ["gcc", "make"],
            "apk": ["build-base"],
            "xbps-install": ["base-devel"],
            "emerge": ["sys-devel/gcc", "sys-devel/make"],
            "eopkg": ["gcc", "make"],
        }))

    arm = [_which(x) for x in ("arm-none-eabi-as", "arm-none-eabi-ld", "arm-none-eabi-objcopy")]
    deps.append(Dependency(
        "arm_binutils", "ARM binutils (arm-none-eabi)", all(arm),
        arm[0] or "", required=False,
        packages={
            "apt": ["binutils-arm-none-eabi"],
            "dnf": ["arm-none-eabi-binutils-cs"],
            "yum": ["arm-none-eabi-binutils-cs"],
            "pacman": ["arm-none-eabi-binutils"],
            "zypper": ["cross-arm-none-eabi-binutils"],
            "apk": ["arm-none-eabi-binutils"],
            "xbps-install": ["cross-arm-none-eabi-binutils"],
            "emerge": ["sys-devel/binutils-arm-none-eabi"],
            "eopkg": ["binutils-arm-none-eabi"],
        }))

    png = _has_libpng()
    deps.append(Dependency(
        "libpng", "libpng development headers", png, "png.h" if png else "",
        required=False,
        packages={
            "apt": ["libpng-dev"], "dnf": ["libpng-devel"], "yum": ["libpng-devel"],
            "pacman": ["libpng"], "zypper": ["libpng-devel"], "apk": ["libpng-dev"],
            "xbps-install": ["libpng-devel"], "emerge": ["media-libs/libpng"],
            "eopkg": ["libpng-devel"],
        }))

    git = _which("git")
    deps.append(Dependency(
        "git", "git (to install agbcc)", bool(git), git or "", required=False,
        packages={"any": ["git"]}))

    agbcc = None
    if project is not None:
        p = project.root / "tools" / "agbcc" / "bin" / "agbcc"
        if p.is_file():
            agbcc = str(p)
    agbcc = agbcc or _which("agbcc")
    deps.append(Dependency(
        "agbcc", "agbcc compiler", bool(agbcc), agbcc or "", required=False,
        install_hint=f"installed with git + build.sh from {AGBCC_REPO}"))

    emu = find_emulator()
    deps.append(Dependency(
        "emulator", "mGBA emulator", bool(emu), emu or "", required=False,
        packages={
            "apt": ["mgba-qt"], "dnf": ["mgba-qt"], "yum": ["mgba-qt"],
            "pacman": ["mgba-qt"], "zypper": ["mgba-qt"], "apk": ["mgba"],
            "xbps-install": ["mgba-qt"], "emerge": ["games-emulation/mgba"],
            "eopkg": ["mgba"],
        }))
    return deps


def format_report(deps: list[Dependency], manager: Optional[PackageManager]) -> str:
    lines = ["Dependency report:"]
    for d in deps:
        status = "ok  " if d.ok else "MISS"
        detail = f"  ({d.detail})" if d.detail else ""
        lines.append(f"  [{status}] {d.label}{detail}")
    if manager:
        lines.append(f"Package manager: {manager.label}")
    else:
        lines.append("Package manager: not detected")
    missing = [d for d in deps if not d.ok]
    if missing and manager:
        pkgs: list[str] = []
        for d in missing:
            pkgs += [p for p in d.package_list(manager.id) if p not in pkgs]
        if pkgs:
            lines.append("Install with:")
            lines.append("  " + " ".join(["sudo", *manager.install, *pkgs]))
    for d in missing:
        if d.install_hint:
            lines.append(f"  {d.label}: {d.install_hint}")
    return "\n".join(lines)


def _run(cmd: list[str], sudo: bool = False, cwd: Optional[Path] = None,
         env: Optional[dict] = None) -> int:
    if sudo and os.name == "posix" and getattr(os, "geteuid", lambda: 1)() != 0:
        if not shutil.which("sudo"):
            print(f"  ! need root or sudo to run: {' '.join(cmd)}", file=sys.stderr)
            return 1
        cmd = ["sudo", *cmd]
    print("  $ " + " ".join(cmd), flush=True)
    try:
        return subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env).returncode
    except OSError as exc:
        print(f"  ! {exc}", file=sys.stderr)
        return 1


def install_dependencies(project: Project) -> int:
    """Install missing packages and agbcc. Returns the number of failures."""
    manager = detect_package_manager()
    deps = check_dependencies(project)
    missing = [d for d in deps if not d.ok]
    if not missing:
        print("All dependencies are already installed.")
        return 0
    failures = 0

    if manager:
        pkgs: list[str] = []
        for d in missing:
            for p in d.package_list(manager.id):
                if p not in pkgs:
                    pkgs.append(p)
        if pkgs:
            if manager.update:
                _run(list(manager.update), sudo=True)
            rc = _run([*manager.install, *pkgs], sudo=True)
            if rc != 0:
                failures += 1
                print(f"  ! package installation failed (exit {rc}); "
                      "try installing these manually: " + " ".join(pkgs),
                      file=sys.stderr)
    else:
        print("No supported package manager found; install these manually:", file=sys.stderr)
        for d in missing:
            print(f"  - {d.label} {d.install_hint}", file=sys.stderr)

    # agbcc is not packaged; build it from git when the prerequisites are there.
    agbcc_dep = next((d for d in missing if d.key == "agbcc"), None)
    if agbcc_dep:
        if not shutil.which("git"):
            print("  ! git is missing; cannot install agbcc", file=sys.stderr)
            failures += 1
        elif not _which("gcc", "cc", "clang") or not shutil.which("make"):
            print("  ! gcc and make are required to build agbcc", file=sys.stderr)
            failures += 1
        else:
            failures += install_agbcc(project)
    return failures


def install_agbcc(project: Project) -> int:
    """Clone, build and install agbcc into ``project`` (takes a few minutes)."""
    dest = project.root / "tools" / "agbcc" / "bin" / "agbcc"
    if dest.is_file():
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="pokeeditor-agbcc-"))
    repo = tmp / "agbcc"
    try:
        print(f"Installing agbcc into {project.root / 'tools' / 'agbcc'} ...")
        if _run(["git", "clone", "--depth", "1", AGBCC_REPO, str(repo)]) != 0:
            return 1
        if _run(["./build.sh"], cwd=repo) != 0:
            return 1
        if _run(["./install.sh", str(project.root)], cwd=repo) != 0:
            return 1
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def maybe_install(project: Project, install: bool = False,
                  prompt: bool = True) -> None:
    """Check dependencies and offer/perform installation."""
    deps = check_dependencies(project)
    missing = [d for d in deps if not d.ok]
    manager = detect_package_manager()
    if not missing:
        return
    print("Missing dependencies for building/testing pokeemerald:")
    for d in missing:
        print(f"  - {d.label}")
    if install:
        install_dependencies(project)
        return
    if prompt and sys.stdin.isatty():
        try:
            answer = input("Install the missing dependencies now? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer in ("y", "yes"):
            install_dependencies(project)
            return
    print(format_report(deps, manager))
