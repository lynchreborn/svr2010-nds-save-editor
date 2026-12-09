# PyInstaller build file:  python -m PyInstaller --noconfirm --clean SvR2010SaveEditor.spec
# Produces dist/SvR2010SaveEditor/
#     SvR2010SaveEditor.exe
#     lib/        svr_save.py, svr_tables.py, moves.csv  (loaded at runtime; swap svr_save.py without rebuilding)
#     assets/     icon
#     _internal/  Python + Tk runtime (PyInstaller)
import os
import shutil

NAME = "SvR2010SaveEditor"

a = Analysis(
    ["main.py"],
    pathex=["."],
    datas=[("assets/icon.ico", "assets"), ("assets/icon.png", "assets")],
    # svr_save.py / svr_tables.py are loaded from lib/ at runtime, so PyInstaller can't see what they import.
    # Everything they use is standard library; list it so it's bundled.
    hiddenimports=["argparse", "csv", "glob", "json", "re", "struct", "zlib"],
    excludes=["svr_save", "svr_tables", "blz", "numpy", "PIL", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=False,
    icon="assets/icon.ico",
    upx=False,                 # UPX-packed exes trip antivirus false positives more often
)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)

# lib/ next to the exe (not inside _internal) so users can see and update it
out = os.path.join(DISTPATH, NAME)
shutil.copytree("lib", os.path.join(out, "lib"), dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "blz.py"))
for f in ("README.md", "LICENSE"):
    if os.path.exists(f):
        shutil.copy2(f, out)
