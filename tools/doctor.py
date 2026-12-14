"""Set up and check what a mod project needs from the toolkit, by capability (docs/doctor.md).

    py -3 <toolkit>/tools/doctor.py [--project DIR] [--capability docs|data|plugin|game|re ...] [--install]

The toolkit is found from the project with the finder rules (tools/toolkit_path.py, docs/toolkit-finder.md).
Each line is `OK: <thing>`, `MISSING: <thing> - <fix>` (needed by a chosen capability) or `OPTIONAL: <thing> - <fix>`
(needed only by other capabilities). Exit 1 when anything is MISSING, else 0.

Read-only unless --install, which only fetches a pin the toolkit does not have yet and runs
`git submodule update --init` for empty submodules the chosen capabilities need. A toolkit off the pin is never
moved: the doctor prints the `git worktree add` and D2R_TOOLKIT commands for a pinned worktree and stops. It never
clones, moves or deletes a checkout, and rerunning is a no-op.
"""
from __future__ import annotations

import argparse
import glob
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("_d2r_toolkit_path", HERE / "toolkit_path.py")
tp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tp)

CAPS = ("docs", "data", "plugin", "game", "re")
ALL = CAPS
SUBMODULES = {"third_party/PluginSDK": ("plugin",), "third_party/CascLib": ("data",)}
DEFAULT_GAME = r"C:\Program Files (x86)\Diablo II Resurrected"  # same default as modkit/base.py


def git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


class Report:
    def __init__(self, wanted: set[str]):
        self.wanted, self.missing = wanted, False

    def line(self, caps, thing: str, ok: bool, fix: str = "") -> bool:
        if ok:
            print(f"OK: {thing}")
        elif self.wanted & set(caps):
            self.missing = True
            print(f"MISSING: {thing} - {fix}")
        else:
            print(f"OPTIONAL: {thing} - {fix} (needed for: {', '.join(caps)})")
        return ok


def check_pin(r: Report, project: Path, tk: Path, install: bool) -> bool:
    """False when the found toolkit is not at the pin (the other checks would describe the wrong commit)."""
    found = tp.read_pin(project, tk)
    if found is None:
        # no pin is allowed (docs/toolkit-finder.md), so it never fails the run
        print(f"OPTIONAL: toolkit.version pin - none found from {project}, so any toolkit commit is used; to pin: "
              f'git -C "{tk}" rev-parse HEAD > toolkit.version')
        return True
    f, pin = found
    problem = tp.check_pin(project, tk)
    if problem is None:
        return r.line(ALL, f"toolkit pin {pin}", True)
    if not tp._SHA.fullmatch(pin):
        return r.line(ALL, f"toolkit pin {pin}", False, problem)
    if install and git(tk, "cat-file", "-e", f"{pin}^{{commit}}").returncode:
        git(tk, "fetch", "-q")
    # never move the found checkout: other projects and worktrees beside it use it too
    sha = git(tk, "rev-parse", "--verify", "-q", f"{pin}^{{commit}}").stdout.strip() or pin
    pinned = f"{tk}-{sha[:12]}"
    return r.line(ALL, f"toolkit pin {pin}", False,
                  f"{problem}; make a pinned worktree and point D2R_TOOLKIT at it, then rerun:\n"
                  f'    git -C "{tk}" worktree add --detach "{pinned}" {sha}\n'
                  f'    set "D2R_TOOLKIT={pinned}"            (cmd)\n'
                  f"    $env:D2R_TOOLKIT = '{pinned}'    (PowerShell)")


def check_submodules(r: Report, tk: Path, install: bool) -> None:
    for path, caps in SUBMODULES.items():
        state = git(tk, "submodule", "status", path).stdout[:1]
        if state == "-" and install and r.wanted & set(caps):  # only fill an empty submodule, never move one
            done = git(tk, "submodule", "update", "--init", path)
            if done.returncode:
                print(f"NOTE: git submodule update {path} failed: {done.stderr.strip()}")
            state = git(tk, "submodule", "status", path).stdout[:1]
        cmd = f'git -C "{tk}" submodule update --init {path}'
        fix = {"-": f"not checked out; rerun with --install (or {cmd})",
               "+": f"not at the commit the toolkit records; check for local work in it, then {cmd}",
               "U": f"has merge conflicts; resolve them in {tk / path}"}.get(state, "not a submodule here")
        r.line(caps, f"submodule {path}", state == " ", fix)


def vswhere() -> bool:
    exe = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Microsoft Visual Studio", "Installer",
               "vswhere.exe")
    if not exe.is_file():
        return shutil.which("cl") is not None
    out = subprocess.run([str(exe), "-latest", "-products", "*", "-requires",
                          "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                         capture_output=True, text=True)
    return bool(out.stdout.strip())


def testing_config(tk: Path, project: Path):
    """(config path or None, the configured game folder or '')."""
    p = tk / "testing" / "testing_config.py"
    if not p.is_file():
        return None, ""
    spec = importlib.util.spec_from_file_location("_d2r_testing_config", p)
    tc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tc)
    path = tc.find_config_path(cwd=str(project))
    if not path:
        return None, ""
    try:
        cfg = tc.load(path)
        return path, cfg.install_dir
    except tc.ConfigError as e:
        print(f"NOTE: {e}")
        return path, ""


def check_inputs(r: Report, tk: Path, project: Path) -> None:
    r.line(("plugin", "data"), "CMake", shutil.which("cmake") is not None,
           "install CMake 3.20+ (or the Visual Studio C++ workload, which bundles it) and put it on PATH")
    r.line(("plugin",), "MSVC x64 C++ tools", vswhere(),
           "install Visual Studio or Build Tools with the 'Desktop development with C++' workload")

    cache = Path(os.environ.get("MODKIT_CACHE") or tk / "d2r-data")  # same default as modkit/base.py
    cached = bool(glob.glob(str(cache / "*" / "data" / "global" / "dataversionbuild.txt")))
    r.line(("data",), f"vanilla game data cache ({cache})", cached,
           "run `py -3 -m modkit fetch` in the toolkit once with D2R installed and CascLib built, or set "
           "MODKIT_CACHE to an existing cache")
    dll = Path(os.environ.get("MODKIT_CASCLIB") or tk / "build" / "CascLib" / "Release" / "CascLib.dll")
    r.line(("re",) if cached else ("data", "re"), f"CascLib ({dll})", dll.is_file(),
           f"powershell -ExecutionPolicy Bypass -File \"{tk / 'tools' / 'build_casclib.ps1'}\" (or set MODKIT_CASCLIB)")

    cfg_path, cfg_game = testing_config(tk, project)
    r.line(("game",), f"testing config ({cfg_path or 'none'})", cfg_path is not None,
           f"copy \"{tk / 'testing' / 'testing.example.toml'}\" to modkit-testing.toml in the project, or set "
           "MODKIT_TESTING_CONFIG")
    game = Path(cfg_game or os.environ.get("MODKIT_GAME") or DEFAULT_GAME)
    r.line(("game",) if cached else ("game", "data"), f"D2R install ({game})", (game / "D2R.exe").is_file(),
           "install D2R, or set game.install_dir in the testing config (MODKIT_GAME for modkit fetch)")

    # the globs are the Windows default install places, as in tools/ghidra_query.ps1
    ghidra = os.environ.get("MODKIT_GHIDRA") or next(iter(sorted(
        glob.glob(r"C:\ghidra*\ghidraRun.bat") + glob.glob(r"C:\ghidra\ghidra*\ghidraRun.bat"), reverse=True)), "")
    ghidra = str(Path(ghidra).parent) if ghidra.endswith(".bat") else ghidra
    r.line(("re",), f"Ghidra ({ghidra or 'none'})", bool(ghidra) and Path(ghidra).is_dir(),
           "install Ghidra (with its JDK) and set MODKIT_GHIDRA to its folder")
    work = Path(os.environ.get("MODKIT_GHIDRA_WORK") or r"C:\ghidra-work")  # same default as tools/ghidra_query.ps1
    r.line(("re",), f"analysed D2R project ({work / 'project' / 'D2R.gpr'})", (work / "project" / "D2R.gpr").is_file(),
           f"powershell -ExecutionPolicy Bypass -File \"{tk / 'tools' / 'ghidra_analyze.ps1'}\" (needs the D2R install)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check (and with --install set up) a mod project's toolkit prerequisites.")
    ap.add_argument("--project", type=Path, default=Path.cwd(), help="mod project folder (default: current folder)")
    ap.add_argument("--capability", action="append", choices=CAPS,
                    help="what you will work on (repeatable; default docs): docs, data (tables), plugin (build), "
                         "game (in-game checks), re (reverse engineering)")
    ap.add_argument("--install", action="store_true",
                    help="fetch a missing pin and fill empty submodules the capabilities need (never moves a checkout)")
    a = ap.parse_args(argv)
    r = Report(set(a.capability or ["docs"]))
    project = a.project.resolve()

    r.line(ALL, f"Python {sys.version.split()[0]}", sys.version_info >= (3, 12), "install Python 3.12 or newer")
    if not r.line(ALL, "git", shutil.which("git") is not None, "install Git for Windows and put it on PATH"):
        return 1
    try:
        tk = tp.find_toolkit_dir(project)
    except tp.ToolkitNotFound as e:
        r.line(ALL, "toolkit", False, f"{e} (git clone the toolkit beside the project, then rerun)")
        return 1
    print(f"OK: toolkit {tk}")
    if not check_pin(r, project, tk, a.install):
        return 1
    check_submodules(r, tk, a.install)
    check_inputs(r, tk, project)
    return int(r.missing)


if __name__ == "__main__":
    sys.exit(main())
