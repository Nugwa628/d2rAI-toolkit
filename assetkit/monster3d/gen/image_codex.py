"""`codex` image adapter (the default): a separate Codex worker makes the picture with Codex's native image generation.

Runs `codex exec --skip-git-repo-check -s workspace-write -C <out dir> --json -o <last.txt> [-i ref ...] "<prompt>"`
with OPENAI_API_KEY removed from the environment, so no separately billed API call can happen (ChatGPT login only).
The worker is told to copy the image to the exact output path; the adapter checks it exists and decodes, and writes
`<out>.json` (thread id, prompt, refs, sha256) as provenance.

Preflight, all required: `codex` on PATH, `codex login status` says ChatGPT, `codex features list` has image_generation
true. A failed preflight or a run that returns no image raises CodexBlocker: the agent fixes the cause or picks another adapter explicitly, never a silent
switch to another provider (pick `files` or a local adapter explicitly in `[monster3d.gen] image`).
The prompt goes in on stdin (`-`), so a Windows .cmd shim never sees it on a command line. Stale output is deleted
first and the new file must be newer than the start. Size rule: the decoded shorter side must be at least half the
requested size (Codex picks its own dimensions). OPENAI_API_KEY and CODEX_API_KEY are both removed from the env.
seed and size are only hints in the prompt (Codex has no seed); refs (and init_image) go in as -i for consistency.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


class CodexBlocker(RuntimeError):
    """Codex image generation is not available or returned no image: fix the cause, or set another adapter in
    [monster3d.gen] image and record why (docs/monster-providers.md)."""


def _run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def preflight(exe: str) -> None:
    if not exe:
        raise CodexBlocker("codex is not on PATH")
    login = _run([exe, "login", "status"])
    if "chatgpt" not in (login.stdout + login.stderr).lower():
        raise CodexBlocker("codex login status does not report a ChatGPT login: %s" % (login.stdout + login.stderr).strip())
    feats = _run([exe, "features", "list"]).stdout
    if not re.search(r"^image_generation\s+\S+\s+true\s*$", feats, re.M):
        raise CodexBlocker("codex feature image_generation is not enabled")


def build_prompt(prompt, size, out) -> str:
    return ("Generate one image with your image generation tool: %s\nSquare, about %dx%d pixels, flat plain background. "
            "Save it as a PNG to exactly this path: %s\nReply with only that path." % (prompt, size, size, out))


def command(exe, out_dir, last, refs, text) -> list:
    cmd = [exe, "exec", "--skip-git-repo-check", "-s", "workspace-write", "-C", str(out_dir), "--json", "-o", str(last)]
    for r in refs:
        cmd += ["-i", str(r)]
    return cmd + ["-"]


def thread_id(stream):
    for line in (stream or "").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "thread.started":
            return ev.get("thread_id")
    return None


def generate(prompt, seed, size, out_png, init_image, cfg, refs=()) -> Path:
    exe = cfg.get("codex") or shutil.which("codex")
    preflight(exe)
    out = Path(out_png).resolve()
    refs = ([init_image] if init_image else []) + list(refs)
    text = build_prompt(prompt, size, out)
    out.unlink(missing_ok=True)
    out.with_name(out.name + ".json").unlink(missing_ok=True)
    start = time.time()
    with tempfile.TemporaryDirectory() as td:
        last = Path(td) / "last.txt"
        env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "CODEX_API_KEY")}
        try:
            r = _run(command(exe, out.parent, last, refs, text), env=env, input=text,
                     timeout=int(cfg.get("codex_timeout", 900)))
        except subprocess.TimeoutExpired:
            raise CodexBlocker("codex timed out after %s s" % cfg.get("codex_timeout", 900))
    if r.returncode != 0 or not out.is_file() or out.stat().st_mtime < start - 1:
        raise CodexBlocker("codex returned no image at %s (exit %d): %s" % (out, r.returncode, (r.stderr or r.stdout)[-800:]))
    from PIL import Image
    try:
        with Image.open(out) as im:
            im.verify()
        with Image.open(out) as im:
            w, h = im.size
    except Exception as e:  # noqa: BLE001
        raise CodexBlocker("codex image at %s does not decode: %s" % (out, e))
    if min(w, h) < size // 2:
        raise CodexBlocker("codex image is %dx%d, the shorter side must be at least %d" % (w, h, size // 2))
    prov = {"thread_id": thread_id(r.stdout), "prompt": prompt, "refs": [str(x) for x in refs], "seed_hint": seed,
            "sha256": hashlib.sha256(out.read_bytes()).hexdigest()}
    out.with_name(out.name + ".json").write_text(json.dumps(prov, indent=1))
    return out
