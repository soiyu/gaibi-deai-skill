#!/usr/bin/env python3
"""Backward-compatible entrypoint delegating to scan_local.py."""

from __future__ import annotations

from scan_local import main, scan  # noqa: F401

if __name__ == "__main__":
    raise SystemExit(main())
