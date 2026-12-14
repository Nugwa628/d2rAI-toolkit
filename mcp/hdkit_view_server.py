#!/usr/bin/env python3
"""Deprecated old name of mcp/assetkit_view_server.py (removed the release after the hdkit -> assetkit rename)."""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("assetkit_view_server.py")), run_name="__main__")
