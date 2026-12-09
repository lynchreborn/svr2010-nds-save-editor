# SvR 2010 DS Save Editor

A Windows save editor for **WWE SmackDown vs. Raw 2010** on the Nintendo DS (US version, CXUE). It opens DeSmuME
`.dsv` saves and raw 8 KB `.sav` saves (3DS with TWiLight Menu++, flashcarts), lets you edit them with dropdowns
and limits that match the game's own menus, and writes them back with every checksum recomputed.

Built on `svr_save.py`, the save-format research tool from the same project. Anything the editor doesn't
understand yet is written back byte for byte.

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
shown but can't be changed: editing it by hand moves the calendar without the story events and gives saves the
game doesn't expect. Bytes whose meaning isn't known yet are kept exactly as they were. See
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

### Releasing
1. Bump `APP_VERSION` in `svr_editor/version.py`.
2. Commit, then tag and push: `git tag v0.2.0 && git push origin v0.2.0`.
3. GitHub Actions builds the exe on Windows and creates the release with the zip attached
   (`.github/workflows/build.yml`). Every push to `main` also produces a downloadable build under *Actions*.

The in-app update check reads this repository's latest release through the GitHub API. **It only works while
the repository (and its releases) are public**; on a private repo it reports that no release was found.

## Updating `svr_save.py`

The editor loads `lib/svr_save.py` when it starts, so a newer version can be dropped into `lib/` (next to the
exe, or in the repo) without rebuilding. The editor needs JSON format v10 or newer, and the About page warns if
the library is newer than the version it was tested with.

## Superstar files

| File | What it is |
|---|---|
| `.json` | The same format as `svr_save.py --export-caw`: readable and editable by hand, works across versions (v6-v10 import) |
| `.cas` | The raw 384-byte CAW record, exactly as the game stores it. Checked on import (stats, brand, body type, height, entrance and music must be in range) |

Importing into a Story save asks whether to use the imported superstar's attributes or keep the Story save's
trained ones.

## Tests

```
python -m unittest discover tests -v
```

The tests need sample saves, which aren't in the repo. Put `.dsv` / `.sav` files in `tests/samples/` (it's
git-ignored) or point `SVR_SAMPLES` at a folder. They check:
- every sample opens and saves back byte for byte, both through the backend and through the whole UI (all pages
  and tabs built);
- edits made through the widgets land in the right bytes, with valid checksums;
- `.sav` ↔ `.dsv` conversion, superstar `.cas` / `.json` export and import, backups, and that bad values block a save.

`tests/test_ui_headless.py` runs the real UI code against a small Tkinter stand-in (`tests/tkstub`), so it runs
without a display. It checks logic, not looks.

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
tests/                     backend + headless UI tests
SvR2010SaveEditor.spec     PyInstaller build
build.bat, run_from_source.bat
```

## Credits

Developed by **LyonessDen × Claude**. Save format research and `svr_save.py` by the same team.

Not affiliated with or endorsed by WWE, THQ, Yuke's or Nintendo. No game files are included. Use it with saves
from your own copy of the game, and keep a backup.

Code licensed under the MIT License (see `LICENSE`).
