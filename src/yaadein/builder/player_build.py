"""Isolated player builds: a copy of the player (its node_modules linked, not copied) with a registry generated from
the kit plus, optionally, a build's own components (gift:<kind>/<name>@draftN). Each build gets its own folder, so
parallel Authors and builds never touch each other's files or the repo's player.

A player build takes about a second (Vite + Rolldown), so the Author can compile every attempt.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from yaadein.core import storage
from yaadein.core.config import ROOT
from yaadein.core.kit import KIT_DIR

PLAYER = ROOT / "player"
SKIP_TOP = {"node_modules", "dist"}
SKIP_GENERATED = ("src/kit/components", "src/kit/registry.generated.ts")


def components_key(build_id: int) -> str:
    """Storage prefix of a build's own components: <kind>/<name>/draftN/ (component.json, index.tsx)."""
    return f"builds/{build_id}/components"


def components_dir(build_id: int) -> Path:
    return storage.local_path(components_key(build_id))


class SandboxError(Exception):
    """The player didn't build: for an Author attempt, this is its compile error."""


def _ignore(directory: str, names: list[str]) -> set[str]:
    rel = Path(directory).relative_to(PLAYER).as_posix()
    out = {n for n in names if rel == "." and n in SKIP_TOP}
    return out | {n for n in names if f"{rel}/{n}".lstrip("./") in SKIP_GENERATED}


def _run(cmd: list[str], cwd: Path, env: dict, timeout: int) -> None:
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SandboxError(f"{cmd[1]} took longer than {timeout}s") from None
    if r.returncode:
        raise SandboxError((r.stdout[-3000:] + "\n" + r.stderr[-3000:]).strip())


def build(out: Path, gift_kit: Path | None = None, typecheck: bool = False) -> Path:
    """Builds the player into `out` (replaced). gift_kit: a folder of <kind>/<name>/<version>/ gift components.
    typecheck: also run TypeScript over the player and the components (slower; the Author uses it)."""
    work = Path(tempfile.mkdtemp(prefix="yaadein-player-"))
    try:
        src = work / "player"
        shutil.copytree(PLAYER, src, ignore=_ignore)
        (src / "node_modules").symlink_to(PLAYER / "node_modules")
        env = {**os.environ, "KIT_DIR": str(KIT_DIR)}
        if gift_kit is not None:          # absolute: the generator runs in the copy, not here
            env["GIFT_KIT"] = str(Path(gift_kit).resolve())
        _run(["node", "scripts/gen-registry.mjs"], src, env, 60)
        if typecheck:
            # unused names are style, not errors: they must not cost an Author attempt
            _run(["npx", "tsc", "--noEmit", "-p", ".", "--noUnusedLocals", "false", "--noUnusedParameters", "false"],
                 src, env, 180)
        if out.exists():
            shutil.rmtree(out)
        _run(["npx", "vite", "build", "--outDir", str(out), "--emptyOutDir"], src, env, 180)
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)
