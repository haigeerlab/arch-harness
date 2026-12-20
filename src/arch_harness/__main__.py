"""Module entrypoint for `python3 -m arch_harness`."""

import sys

from arch_harness.cli.main import main

if __name__ == "__main__":
    sys.exit(main())
