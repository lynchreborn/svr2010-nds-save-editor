"""About & Settings page: credits, library info, update check, settings."""
import os
import platform
import sys
import tkinter as tk
from tkinter import ttk

from .. import backend as B
from ..settings import config_dir
from ..version import APP_NAME, APP_VERSION, CREDITS, RELEASES_URL, REPO_URL
from ..widgets import ScrollFrame, Section


class AboutPage(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, style="TFrame")
        self.app = app
        sf = ScrollFrame(self)
        sf.pack(fill="both", expand=True)
        f = ttk.Frame(sf.body, padding=(0, 0, 12, 12))
        f.pack(fill="both", expand=True)

        sec = Section(f, APP_NAME, f"Version {APP_VERSION}").pack()
        ttk.Label(sec.body, text="A save editor for WWE SmackDown vs. Raw 2010 on the Nintendo DS (US, CXUE).",
                  style="Panel.TLabel").pack(anchor="w")
        ttk.Label(sec.body, text="Developed by " + " × ".join(CREDITS), style="Value.TLabel").pack(anchor="w", pady=(8, 0))
        ttk.Label(sec.body, text="Save format research and svr_save.py by LyonessDen with Claude. "
                                 "Not affiliated with WWE, THQ or Nintendo.",
                  style="Muted.TLabel", wraplength=820, justify="left").pack(anchor="w", pady=(4, 8))
        links = ttk.Frame(sec.body, style="Panel.TFrame")
        links.pack(anchor="w")
        ttk.Button(links, text="GitHub repository", command=lambda: app.open_url(REPO_URL)).pack(side="left")
        ttk.Button(links, text="Releases", command=lambda: app.open_url(RELEASES_URL)).pack(side="left", padx=6)

        sec = Section(f, "Updates").pack()
        row = ttk.Frame(sec.body, style="Panel.TFrame")
        row.pack(anchor="w", fill="x")
        ttk.Button(row, text="Check for updates now", style="Blue.TButton",
                   command=lambda: app.check_updates(manual=True)).pack(side="left")
        self.update_lbl = ttk.Label(row, text="", style="Muted.TLabel", wraplength=600, justify="left")
        self.update_lbl.pack(side="left", padx=12)
        self.chk = tk.BooleanVar(value=bool(app.settings["check_updates"]))
        ttk.Checkbutton(sec.body, text="Check for updates when the program starts", variable=self.chk,
                        command=self._save_chk).pack(anchor="w", pady=(10, 0))

        sec = Section(f, "Saving").pack()
        self.bak = tk.BooleanVar(value=bool(app.settings["backup_on_overwrite"]))
        ttk.Checkbutton(sec.body, text="Keep a backup copy (.bak) the first time a file is overwritten in a session",
                        variable=self.bak, command=self._save_bak).pack(anchor="w")

        sec = Section(f, "Names (moves.csv)", "Move, entrance and music names come from moves.csv. The bundled one "
                                              "is used unless you pick a folder with your own (made by "
                                              "svr_tables.py dump). Takes effect the next time a save is opened.").pack()
        self.names_lbl = ttk.Label(sec.body, text="", style="Panel.TLabel", wraplength=820, justify="left")
        self.names_lbl.pack(anchor="w")
        row = ttk.Frame(sec.body, style="Panel.TFrame")
        row.pack(anchor="w", pady=(8, 0))
        ttk.Button(row, text="Choose folder...", command=self._pick_names).pack(side="left")
        ttk.Button(row, text="Use the bundled moves.csv", command=self._clear_names).pack(side="left", padx=6)
        self._show_names()

        info = B.library_info()
        sec = Section(f, "Technical").pack()
        rows = [("svr_save.py", f"format v{info['format_version']}" +
                 ("" if info["tested"] else "  (newer than this editor was tested with)")),
                ("Library folder", info["folder"] or "?"),
                ("Move table (svr_tables.py)", "loaded" if info["moves_table"] else f"missing: {info['tables_error']}"),
                ("Settings and log", config_dir()),
                ("Python / Tk", f"{platform.python_version()} / {tk.TkVersion}  ({platform.system()} {platform.release()})")]
        for r, (k, v) in enumerate(rows):
            ttk.Label(sec.body, text=k, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 18), pady=2)
            ttk.Label(sec.body, text=v, style="Panel.TLabel", wraplength=640, justify="left").grid(
                row=r, column=1, sticky="w", pady=2)
        ttk.Button(sec.body, text="Open settings / log folder", command=lambda: app.open_folder(config_dir())).grid(
            row=len(rows), column=0, sticky="w", pady=(10, 0))

    def _save_chk(self):
        self.app.settings["check_updates"] = bool(self.chk.get())
        self.app.settings.save()

    def _save_bak(self):
        self.app.settings["backup_on_overwrite"] = bool(self.bak.get())
        self.app.settings.save()

    def _show_names(self):
        d = self.app.settings.get("names_folder")
        cur = self.app.names_source or "none found (moves show as codes like FG362)"
        self.names_lbl.configure(text=f"In use: {cur}" + (f"\nChosen folder: {d}" if d else ""))

    def _pick_names(self):
        d = self.app.ask_dir(title="Folder with moves.csv")
        if not d:
            return
        if not os.path.isfile(os.path.join(d, "moves.csv")):
            return self.app.error("No moves.csv", "That folder has no moves.csv in it.")
        self.app.settings["names_folder"] = d
        self.app.settings.save()
        self._show_names()
        self.app.status("moves.csv folder saved; reopen the save to use it")

    def _clear_names(self):
        self.app.settings["names_folder"] = ""
        self.app.settings.save()
        self._show_names()

    def set_update_text(self, text):
        self.update_lbl.configure(text=text)
