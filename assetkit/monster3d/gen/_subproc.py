"""Shared by the mesh adapters that run a model in its own venv: run the command, retry on CUDA out-of-memory."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path


def run(name, cmd, out, tries=3, wait=20) -> Path:
    """Run cmd (a runner script in the model's venv) until `out` exists. The GPU is shared with other lanes, so an
    out-of-memory is retried after `wait` seconds; any other failure raises at once."""
    for i in range(tries):
        t = time.time()
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        sys.stdout.write(r.stdout)
        if r.returncode == 0 and Path(out).is_file():
            print("%s: %.0fs" % (name, time.time() - t))
            return Path(out)
        if "out of memory" in (r.stderr + r.stdout).lower() and i + 1 < tries:
            time.sleep(wait)
            continue
        raise RuntimeError("%s failed (exit %d):\n%s" % (name, r.returncode, r.stderr[-2000:]))
    raise RuntimeError("%s: out of GPU memory after %d tries" % (name, tries))
