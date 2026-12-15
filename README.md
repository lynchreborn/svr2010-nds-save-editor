# SvR 2010 DS Save Editor

A Windows save editor for **WWE SmackDown vs. Raw 2010** on the Nintendo DS (US version, CXUE). It opens DeSmuME
`.dsv` saves and raw 8 KB `.sav` saves (3DS with TWiLight Menu++, flashcarts, MelonDS), lets you edit them with dropdowns
and limits that match the game's own menus, and writes them back with every checksum recomputed.

Two .cas samples (The Fiend and Ryback) are available in /cas_samples/ folder of this repository.

Built on `svr_save.py`, the save-format research tool. Anything the editor doesn't
understand yet is written back byte for byte.

## Web version (phones, Mac, Linux)

**https://lynchreborn.github.io/svr2010-nds-save-editor/** runs the same editor in a browser, on any device.
It runs the same `svr_save.py` as the desktop app (through [Pyodide](https://pyodide.org), Python compiled
to WebAssembly), so it reads and writes saves exactly the same way. Your save never leaves your device.

- Every section and feature of the desktop app, including Created Superstar `.json` / `.cas` import and export.
- The first visit downloads the Python runtime (about 13 MB); after that it's cached.
- Chrome and Edge on a computer can save straight back into the file you opened. Other browsers, and
  phones, download the edited save as a new file (your original stays as it was).
- **On a phone, the edited save lands in your Downloads folder.** To use it, copy it over the original save
  yourself (with your file manager, or your emulator's import option). Keep a copy of the original first.
- On a phone, *Add to Home Screen* keeps it one tap away.

To test the web version on your own PC, run `run_web_locally.bat` (or `python web/serve_local.py`) and
open `http://localhost:8000/web/`. The window shows the address to use from a phone on the same Wi-Fi.

## Features

| Section | What you can do |
|---|---|
| **Main** | Edit the player record (wins / losses / draws per difficulty). Overview of the save: file format and checksum status, Created Superstars, cards held, every Story save's superstar, money, health, chapter / week / day |
| **Cards (Main)** | Every card in the main collection, in game order, as Match / Extras / Profile tabs. Count (Match cards, 0-99), Obtained and NEW for each card. Bulk buttons: obtain or remove all, by group (arenas, CAW items, finishers), clear NEW tags, set every Match count |
| **Created Superstars** | Original 1-3: name, brand, entrance, music, attributes, body type, height, skin colour, head, upper body, lower body, costume and all 28 move slots. Every item and move is a dropdown with its in-game name. Colours are 1-64 like the menu sliders. Items locked behind a card show which Extras card they need. The game's Part 1 / Part 2 rule (one paint or logo plus one item per area) is applied to the lists. **Export / Import** a superstar as editable `.json` or as a raw `.cas` record |
| **Story Mode** | Story saves 1-3: money, the Story superstar's attributes, main health with a live Condition icon preview, the Story card set, and the Story superstar (same editor as above, with Export / Import) |
| **About & Settings** | Credits, update check against this repo's releases, backup option, custom `moves.csv` folder |

Also:
- **Save As `.dsv` or `.sav`**, which converts between DeSmuME and 3DS / flashcart saves. A DeSmuME footer is created when needed.
- A backup (`.bak`) of a file is made the first time you overwrite it in a session.
- Bad values are refused with a readable message before anything is written; your file is never half-written.
- Errors are logged to `%APPDATA%\SvR2010SaveEditor\editor.log`.

### What isn't editable (on purpose)
Story progress (chapter, week, day, events, training points, gym rankings, the four hidden health values) is
shown but can't be changed: editing it by hand moves the calendar without the story events and gives saves the game doesn't expect. Bytes whose meaning isn't known yet are kept exactly as they were. See
the project's save format notes (`svr2010_save_format.md`) for the full list.

## Download and run

1. Get `SvR2010SaveEditor-vX.Y.Z-windows.zip` from [Releases](../../releases).
2. Extract the whole folder somewhere (not inside the zip).
3. Run `SvR2010SaveEditor.exe`. Python isn't needed: it's bundled. Works on Windows 10 and 11.

Keep the folder together:

```
SvR2010SaveEditor/
  SvR2010SaveEditor.exe
  lib/          svr_save.py, svr_tables.py, moves.csv   <- the save code and names, loaded at start-up
  _internal/    the bundled Python and Tk runtime
```

Windows SmartScreen may warn about an unknown publisher because the exe isn't code-signed. Choose
*More info > Run anyway*. You can also drag a save file onto the exe to open it.

## Run from source

Double-click `run_from_source.bat`. It looks for Python 3.9+ (3.13 recommended) and, if there isn't one,
offers to install Python 3.13 with winget or opens the download page. Or run it yourself:

```
python main.py [path\to\save.dsv]
```

No pip packages are needed to run it: only the standard library and Tkinter.

## Build the exe

```
git clone https://github.com/lynchreborn/svr2010-nds-save-editor.git
cd svr2010-nds-save-editor
build.bat
```

`build.bat` installs PyInstaller (`requirements-build.txt`), runs the tests, builds
`dist\SvR2010SaveEditor\` and zips it as `dist\SvR2010SaveEditor-vX.Y.Z-windows.zip`.

The manual equivalent:

```
python -m pip install -r requirements-build.txt
python -m PyInstaller --noconfirm --clean SvR2010SaveEditor.spec
```

## Updating `svr_save.py`

The editor loads `lib/svr_save.py` when it starts, so a newer version can be dropped into `lib/` (next to the
exe, or in the repo) without rebuilding. The editor needs JSON format v10 or newer, and the About page warns if
the library is newer than the version it was tested with.

## Superstar files

| File | What it is |
|---|---|
| `.json` | The same format as `svr_save.py --export-caw`: readable and editable by hand |
| `.cas` | The raw 384-byte CAW record, exactly as the game stores it. Checked on import (stats, brand, body type, height, entrance and music must be in range) |

Importing into a Story save asks whether to use the imported superstar's attributes or keep the Story save's
trained ones.

## Project layout

```
main.py                    entry point
svr_editor/
  backend.py               loads lib/svr_save.py, save document, option lists, superstar files (no Tk)
  app.py                   main window, sidebar, open / save, update check, error handling
  theme.py                 dark theme (logo colours: SmackDown blue, RAW red, chrome)
  widgets.py               scroll area, panels, number fields, dropdowns, lazy tabs
  pages/                   main, cards, caw (Created Superstars), story, about
  settings.py, updater.py, version.py
lib/                       svr_save.py, svr_tables.py, moves.csv
assets/                    icon
web/                       the web version: index.html, css/, js/ (pages), py/web_api.py, serve_local.py
tests/                     backend, headless UI and web tests
SvR2010SaveEditor.spec     PyInstaller build
build.bat, run_from_source.bat, run_web_locally.bat
```

## Credits

Developed by **LyonessDen × Claude**. Save format research and `svr_save.py` by the same team.

Not affiliated with or endorsed by WWE, THQ, Yuke's or Nintendo. No game files are included. Use it with saves
from your own copy of the game, and keep a backup.

Code licensed under the MIT License (see `LICENSE`).
