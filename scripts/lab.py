#!/usr/bin/env python3
"""router-lab 命令行入口。"""

from __future__ import annotations

if __name__ == "__main__":
    from supports.cli import main

    raise SystemExit(main())
else:
    raise Exception("This script should only be run as the main module.")
