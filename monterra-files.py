#!/usr/bin/python3
# Monterra Files – the file manager of the Monterra family for Linux Mint / Cinnamon
# License: GPL-3.0-or-later
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from monterra_files.app import main  # noqa: E402

sys.exit(main())
