"""``python -m catpart.assembly``: build one assembly graph and print it."""

from __future__ import annotations

import sys

from catpart.assembly.cli import main

if __name__ == "__main__":
    sys.exit(main())
