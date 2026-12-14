"""Count the data rows of a tab-separated table (a stand-in for a mod's own tool)."""
from __future__ import annotations

import sys
from pathlib import Path


def count_rows(path: Path) -> int:
    lines = [line for line in path.read_text("utf-8").splitlines() if line.strip()]
    return max(len(lines) - 1, 0)  # the first line is the header


if __name__ == "__main__":
    print(count_rows(Path(sys.argv[1])))
