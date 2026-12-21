"""``python -m pyfix`` runs the command line (same as the ``pyfix`` script)."""

import sys

from pyfix.cli.main import main

if __name__ == "__main__":
    sys.exit(main())
