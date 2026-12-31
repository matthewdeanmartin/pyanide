"""Lets `python -m pyanide` work, as well as the `python -m pyanide NAME` of earlier versions"""

import sys

from pyanide.cli import main

if __name__ == "__main__":
    sys.exit(main(allow_old_style=True))
