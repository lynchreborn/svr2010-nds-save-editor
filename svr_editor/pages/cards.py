"""Card collection editor. Used by the Cards (Main) page and by each Story save (its own card set)."""
import tkinter as tk
from tkinter import ttk

from .. import theme as T
from ..widgets import IntField, LazyNotebook, ScrollFrame

CAT_TITLES = {"match": "Match", "extras": "Extras", "profile": "Profile"}
CAT_HELP = {
    "match": "Match cards are used up in matches. Count 0-99 (the game cuts anything higher to 99). A card you hold "
             "is always obtained; obtained with count 0 means you had it and used it up.",
    "extras": "Extras are permanent unlocks: arenas, Create-A-Superstar items and finishers. Obtained = unlocked. "
              "NEW is the tag the Card Gallery shows until you look at the card.",
    "profile": "Profile cards are permanent, one per superstar. Obtained = in your gallery.",
}
EXTRAS_GROUPS = [("Arenas", 0, 25), ("Create-A-Superstar items", 25, 45), ("Finishers", 45, 110)]


class CardRow:
    def __init__(self, editor, key, entry):
        self.editor, self.key, self.entry = editor, key, entry
        self.has_count = "count" in entry or editor.counted
        self.obtained = tk.BooleanVar(value=bool(entry.get("obtained")) or entry.get("count", 0) > 0)
        self.new = tk.BooleanVar(value=bool(entry.get("new")))
        self.count = None
        self._busy = False

    def build(self, parent, row):
        num, _, name = self.key.partition(" ")
        ttk.Label(parent, text=num, style="Muted.TLabel", width=4).grid(row=row, column=0, sticky="w", pady=2)
        ttk.Label(parent, text=name, style="Panel.TLabel").grid(row=row, column=1, sticky="w", padx=(0, 12))
        col = 2
        if self.has_count:
            self.count = IntField(parent, 0, 99, self.editor.changes, width=4, on_change=self._count_changed)
            self.count.set(self.entry.get("count", 0))
            self.count.grid(row=row, column=col, padx=6)
        col = 3
        ttk.Checkbutton(parent, variable=self.obtained, command=self._obtained_changed).grid(row=row, column=col, padx=14)
        ttk.Checkbutton(parent, variable=self.new, command=self._new_changed).grid(row=row, column=col + 1, padx=14)

    # the game's rules, applied as you click
    def _count_changed(self, v):
        if v > 0 and not self.obtained.get():
            self.obtained.set(True)

    def _obtained_changed(self):
        if not self.obtained.get():
            self.new.set(False)
            if self.count:
                self.count.set(0)
        self.editor.changes.changed()

    def _new_changed(self):
        if self.new.get():
            self.obtained.set(True)
        self.editor.changes.changed()

    def set_state(self, obtained=None, new=None, count=None):
        if count is not None and self.count:
            self.count.set(count)
        if obtained is not None:
            self.obtained.set(obtained)
            if not obtained:
                self.new.set(False)
                if self.count:
                    self.count.set(0)
        if new is not None:
            self.new.set(new and self.obtained.get())

    def apply(self):
        ob, nw = bool(self.obtained.get()), bool(self.new.get())
        if self.has_count:
            cnt = self.count.get() if self.count else self.entry.get("count", 0)
            self.entry.clear()
            self.entry.update({"count": cnt, "obtained": ob or cnt > 0, "new": nw and (ob or cnt > 0)})
        else:
            self.entry.clear()
            self.entry.update({"obtained": ob, "new": nw and ob})


class CardsEditor(ttk.Frame):
    """cards = the model's {"match": {...}, "extras": {...}, ...} dict for one collection"""

    def __init__(self, parent, cards, changes, story=False):
        super().__init__(parent, style="TFrame")
        self.cards, self.changes, self.story = cards, changes, story
        self.rows = {}           # cat -> [CardRow] (only for built tabs)
        self.nb = LazyNotebook(self)
        self.nb.pack(fill="both", expand=True)
        for cat in cards:
            n = len(cards[cat])
            self.nb.add_lazy(f"{CAT_TITLES.get(cat, cat.title())} ({n})", lambda f, c=cat: self._build(f, c))

    @property
    def counted(self):
        return False

    def _build(self, frame, cat):
        bar = ttk.Frame(frame, style="TFrame", padding=(0, 10, 0, 8))
        bar.pack(fill="x")
        rows = [CardRow(self, k, e) for k, e in self.cards[cat].items()]
        for r in rows:
            r.has_count = cat == "match"
        self.rows[cat] = rows

        def all_(fn):
            with self.changes.quiet():
                for r in rows:
                    fn(r)
            self.changes.changed()

        ttk.Button(bar, text="Obtain all", style="Small.TButton",
                   command=lambda: all_(lambda r: r.set_state(obtained=True, count=max(1, r.count.get())
                                                                  if r.count else None))).pack(side="left")
        ttk.Button(bar, text="Remove all", style="Small.TButton",
                   command=lambda: all_(lambda r: r.set_state(obtained=False))).pack(side="left", padx=6)
        ttk.Button(bar, text="Clear NEW tags", style="Small.TButton",
                   command=lambda: all_(lambda r: r.set_state(new=False))).pack(side="left")
        ttk.Button(bar, text="Tag obtained as NEW", style="Small.TButton",
                   command=lambda: all_(lambda r: r.set_state(new=True))).pack(side="left", padx=6)
        if cat == "match":
            ttk.Label(bar, text="Set every count to", style="MutedBg.TLabel").pack(side="left", padx=(18, 6))
            n = IntField(bar, 0, 99, width=4, style_bg=None)
            n.set(99)
            n.pack(side="left")
            ttk.Button(bar, text="Apply", style="Small.TButton",
                       command=lambda: all_(lambda r: (r.count.set(n.get()), r._count_changed(n.get())))
                       ).pack(side="left", padx=6)
        ttk.Label(frame, text=CAT_HELP.get(cat, ""), style="MutedBg.TLabel", wraplength=860,
                  justify="left").pack(anchor="w", pady=(0, 8))

        sf = ScrollFrame(frame, bg=T.PANEL)
        sf.pack(fill="both", expand=True)
        grid = ttk.Frame(sf.body, style="Panel.TFrame", padding=(16, 10))
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(1, weight=1)
        heads = ["#", "Card", "Count" if cat == "match" else "", "Obtained", "NEW"]
        for c, h in enumerate(heads):
            ttk.Label(grid, text=h, style="Muted.TLabel").grid(row=0, column=c, sticky="w" if c < 2 else "", pady=(0, 6))
        r = 1
        with self.changes.quiet():
            for i, row in enumerate(rows):
                if cat == "extras" and not self.story:
                    for title, lo, hi in EXTRAS_GROUPS:
                        if i == lo:
                            self._group_header(grid, r, title, lo, hi, rows, all_)
                            r += 1
                row.build(grid, r)
                r += 1

    def _group_header(self, grid, r, title, lo, hi, rows, all_):
        f = ttk.Frame(grid, style="Panel.TFrame")
        f.grid(row=r, column=0, columnspan=5, sticky="ew", pady=(12, 4))
        ttk.Label(f, text=f"{title}  ({lo + 1}-{hi})", style="Value.TLabel").pack(side="left")
        ttk.Button(f, text="Remove group", style="Small.TButton",
                   command=lambda: all_(lambda x: x.set_state(obtained=False) if lo <= rows.index(x) < hi else None)
                   ).pack(side="right")
        ttk.Button(f, text="Obtain group", style="Small.TButton",
                   command=lambda: all_(lambda x: x.set_state(obtained=True) if lo <= rows.index(x) < hi else None)
                   ).pack(side="right", padx=6)

    def apply(self):
        for rows in self.rows.values():
            for r in rows:
                r.apply()
