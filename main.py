#!/usr/bin/env python3
"""SvR 2010 DS Save Editor - start here.  python main.py [save.dsv]"""
import os
import sys

if sys.version_info < (3, 9):
    sys.exit("This editor needs Python 3.9 or newer (3.13 recommended): https://www.python.org/downloads/")

try:
    import tkinter  # noqa: F401
except ImportError:
    sys.exit("Tkinter is missing. Reinstall Python from python.org and keep 'tcl/tk and IDLE' ticked.")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from svr_editor.app import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
