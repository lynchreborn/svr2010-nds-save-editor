"""Main page: the player record (editable) and an overview of the save (read-only)."""
import os
from tkinter import ttk

from .. import backend as B
from ..widgets import IntField, ScrollFrame, Section

RECORD_ROWS = (("easy", "Easy"), ("normal", "Normal"), ("hard", "Hard"), ("multi_card_play", "Multi-Card Play"))


class MainPage(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, style="TFrame")
        self.app = app
        sf = ScrollFrame(self)
        sf.pack(fill="both", expand=True)
        f = ttk.Frame(sf.body, padding=(0, 0, 12, 12))
        f.pack(fill="both", expand=True)

        rec = app.doc.model["progress"]["record_table"]
        sec = Section(f, "Player record", "The Record screen: wins, losses and draws per difficulty (0-99 each).").pack()
        g = sec.body
        for c, h in enumerate(("", "Wins", "Losses", "Draws")):
            ttk.Label(g, text=h, style="Muted.TLabel").grid(row=0, column=c, padx=(0, 24) if c == 0 else 10, sticky="w")
        self.fields = {}
        with app.changes.quiet():
            for r, (key, title) in enumerate(RECORD_ROWS, start=1):
                ttk.Label(g, text=title, style="Panel.TLabel").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 24))
                for c, k in enumerate(("wins", "losses", "draws"), start=1):
                    w = IntField(g, 0, 99, app.changes, width=5)
                    w.set(rec[key][k])
                    w.grid(row=r, column=c, padx=10, pady=3)
                    self.fields[(key, k)] = w

        self.overview = ttk.Frame(f, style="TFrame")
        self.overview.pack(fill="both", expand=True)
        self.refresh()

    def apply(self):
        rec = self.app.doc.model["progress"]["record_table"]
        for (key, k), w in self.fields.items():
            rec[key][k] = w.get()

    def refresh(self):
        """rebuild the read-only overview from the model (called whenever the page is shown)"""
        for w in self.overview.winfo_children():
            w.destroy()
        doc = self.app.doc
        sm = B.summary(doc.model)
        f = self.overview

        sec = Section(f, "Save file").pack()
        crc = "all OK" if doc.crc_ok else "some don't match (the game may reject this save); they're recomputed when you save"
        kind = "DeSmuME .dsv (save + footer)" if doc.kind == "dsv" else "raw .sav (no footer)"
        self._kv(sec.body, [("File", os.path.basename(doc.path)), ("Folder", os.path.dirname(doc.path)),
                            ("Format", kind), ("Checksums", crc)])

        sec = Section(f, "Created Superstars").pack()
        used = [n for _, n in sm["caws"] if n is not None]
        self._kv(sec.body, [("Created", f"{len(used)} of 3")] +
                 [(f"Original {slot}", name if name is not None else "empty") for slot, name in sm["caws"]])

        sec = Section(f, "Cards (main collection)").pack()
        c = sm["cards"]
        self._kv(sec.body, [("Match cards obtained", f"{c['match'][0]} of {c['match'][1]}"),
                            ("Extras unlocked", f"{c['extras'][0]} of {c['extras'][1]}"),
                            ("Profile cards", f"{c['profile'][0]} of {c['profile'][1]}")])
        ttk.Label(sec.body, text="Match cards held", style="Value.TLabel").grid(row=10, column=0, sticky="w", pady=(12, 4))
        grid = ttk.Frame(sec.body, style="Panel.TFrame")
        grid.grid(row=11, column=0, columnspan=4, sticky="w")
        per_col = 6
        for i, (label, count) in enumerate(sm["match_counts"]):
            r, col = i % per_col, (i // per_col) * 2
            ttk.Label(grid, text=label.partition(" ")[2], style="Muted.TLabel").grid(row=r, column=col, sticky="w", padx=(0, 6))
            ttk.Label(grid, text=f"x{count}", style="Value.TLabel" if count else "Muted.TLabel").grid(
                row=r, column=col + 1, sticky="w", padx=(0, 28))

        sec = Section(f, "Story Mode").pack()
        st = sm["stories"]
        self._kv(sec.body, [("Story saves", f"{sum(1 for s in st if s['in_use'])} of 3")])
        row = 1
        for s in st:
            box = ttk.Frame(sec.body, style="Panel.TFrame")
            box.grid(row=row, column=0, columnspan=4, sticky="w", pady=(10, 0))
            row += 1
            if not s["in_use"]:
                ttk.Label(box, text=f"Story save {s['slot']}: not started", style="Muted.TLabel").pack(anchor="w")
                continue
            ttk.Label(box, text=f"Story save {s['slot']}: {s['name']}", style="Value.TLabel").pack(anchor="w")
            lines = [f"Money ${s['money']:,}     Health {s['health']} of {s['health_full']}  ({s['condition']})",
                     f"Week {s['week']} (Chapter {s['chapter']}, {s['show']})     {s['day']}     "
                     f"Time played {s['time_played']}"]
            for ln in lines:
                ttk.Label(box, text=ln, style="Muted.TLabel").pack(anchor="w")

    @staticmethod
    def _kv(parent, rows):
        for r, (k, v) in enumerate(rows):
            ttk.Label(parent, text=k, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 24), pady=2)
            ttk.Label(parent, text=v, style="Panel.TLabel").grid(row=r, column=1, sticky="w", pady=2)
