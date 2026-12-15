"""Story Mode saves 1-3: money, the Story superstar's attributes, main health, the Story card set and the Story
superstar. Story progress (chapter, day, events, training...) is shown but not editable, by design: changing it
by hand gives saves the game doesn't expect."""
from tkinter import ttk

from .. import backend as B
from ..widgets import IntField, LazyNotebook, ScrollFrame, Section
from .cards import CardsEditor
from .caw import CawSlotView


class StorySlotView(ttk.Frame):
    def __init__(self, parent, app, n):
        super().__init__(parent, style="TFrame", padding=(0, 10, 0, 0))
        self.app, self.n = app, n
        self.cards = self.caw_view = None
        self.prog_apply = None
        self._ready = False             # progress widgets built
        slot = app.doc.model["story_slots"][n]
        if not slot.get("in_use"):
            Section(self, "Not started", "This Story Mode slot is empty. Start a Story in the game to use it.").pack()
            return
        self.nb = LazyNotebook(self)
        self.nb.pack(fill="both", expand=True)
        self.nb.add_lazy("Progress", self._progress)
        self.nb.add_lazy("Cards", self._cards)
        self.nb.add_lazy("Superstar", self._caw)

    def slot(self):
        return self.app.doc.model["story_slots"][self.n]

    def _progress(self, frame):
        sf = ScrollFrame(frame)
        sf.pack(fill="both", expand=True)
        f = ttk.Frame(sf.body, padding=(0, 12, 12, 12))
        f.pack(fill="both", expand=True)
        s = self.slot()
        p = s["progress"]
        info = B.story_info(s)
        ch = self.app.changes

        with ch.quiet():
            sec = Section(f, "Editable", "Money, the Story superstar's attributes (training raises these, not the "
                                         "Created Superstar's) and main health.").pack()
            g = sec.body
            ttk.Label(g, text="Money ($)", style="Panel.TLabel").grid(row=0, column=0, sticky="w", pady=4, padx=(0, 14))
            money = IntField(g, 0, 0xFFFFFFFF, ch, width=12)
            money.set(p["money"])
            money.grid(row=0, column=1, columnspan=2, sticky="w")

            stats = {}
            ttk.Label(g, text="Attributes (0-10)", style="Panel.TLabel").grid(row=1, column=0, sticky="w", pady=(12, 4))
            sg = ttk.Frame(g, style="Panel.TFrame")
            sg.grid(row=1, column=1, columnspan=6, sticky="w", pady=(12, 4))
            for i, key in enumerate(("durability", "power", "submission", "speed")):
                ttk.Label(sg, text=key.title(), style="Muted.TLabel").grid(row=0, column=2 * i, padx=(0 if i == 0 else 18, 6))
                stats[key] = IntField(sg, 0, 10, ch, width=4,
                                      on_change=(lambda v: self._dur_changed()) if key == "durability" else None)
                stats[key].set((p.get("stats") or {}).get(key, 0))
                stats[key].grid(row=0, column=2 * i + 1)

            ttk.Label(g, text="Main health", style="Panel.TLabel").grid(row=2, column=0, sticky="w", pady=(12, 4))
            hrow = ttk.Frame(g, style="Panel.TFrame")
            hrow.grid(row=2, column=1, columnspan=6, sticky="w", pady=(12, 4))
            dur = stats["durability"].get()
            health = IntField(hrow, 0, B.health_full(dur), ch, width=5, on_change=lambda v: self._show_condition())
            health.set(p["health"])
            health.pack(side="left")
            self.full_lbl = ttk.Label(hrow, text="", style="Muted.TLabel")
            self.full_lbl.pack(side="left", padx=8)
            ttk.Button(hrow, text="Heal to full", style="Small.TButton",
                       command=lambda: health.set(B.health_full(stats["durability"].get()))).pack(side="left", padx=8)
            self.cond_lbl = ttk.Label(g, text="", style="Good.TLabel")
            self.cond_lbl.grid(row=3, column=1, columnspan=6, sticky="w")
            self.money, self.stats, self.health, self.story_info = money, stats, health, info
            self._ready = True
            self._dur_changed()

            sec = Section(f, "Story progress (read-only)", "Shown for reference. Changing these by hand only moves "
                                                           "the calendar without the story events, so the editor "
                                                           "keeps them exactly as the game wrote them.").pack()
            rows = [
                ("Chapter", f"{info.get('chapter', '?')}   (week {info.get('week', '?')}, {info.get('show', '?')})"),
                ("Day", info.get("day", "?")),
                ("Time played", info.get("time_played", "?")),
                ("Other health values", ", ".join(map(str, info.get("other_health", []))) or "?"),
            ]
            tp = info.get("training_points")
            if tp:
                rows.append(("Training points", ", ".join(f"{k.title()} {v}" for k, v in tp.items())))
            for g_name, (num, score) in (info.get("gym_rankings") or {}).items():
                if any(x is not None for x in num + score):
                    fmt = lambda xs: " / ".join("---" if x is None else str(x) for x in xs)
                    rows.append((g_name.replace("_", " ").title(), f"number {fmt(num)}    score {fmt(score)}"))
            for r, (k, v) in enumerate(rows):
                ttk.Label(sec.body, text=k, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 18), pady=2)
                ttk.Label(sec.body, text=v, style="Panel.TLabel").grid(row=r, column=1, sticky="w", pady=2)

        def apply():
            p = self.slot()["progress"]
            p["money"] = money.get()
            p["stats"] = {k: w.get() for k, w in stats.items()}
            p["health"] = min(health.get(), B.health_full(p["stats"]["durability"]))
        self.prog_apply = apply

    def _dur_changed(self):
        if not self._ready:
            return
        full = B.health_full(self.stats["durability"].get())
        self.health.set_range(0, full)            # lowering Durability pulls health down with it
        self.full_lbl.configure(text=f"of {full}  (full = 100 + 10 x Durability)")
        self._show_condition()

    def _show_condition(self):
        if not self._ready:
            return
        _, text = B.condition(self.health.get(), self.story_info.get("other_health"), self.stats["durability"].get())
        self.cond_lbl.configure(text=f"Condition icon: {text}")

    def _cards(self, frame):
        self.cards = CardsEditor(frame, self.slot()["progress"]["cards"], self.app.changes, story=True)
        self.cards.pack(fill="both", expand=True, pady=(10, 0))

    def _caw(self, frame):
        self.caw_view = CawSlotView(frame, self.app, "story", self.n)
        self.caw_view.pack(fill="both", expand=True)

    def apply(self):
        if self.prog_apply:
            self.prog_apply()
        if self.cards:
            self.cards.apply()
        if self.caw_view:
            self.caw_view.apply()

    def refresh_progress(self):
        """after a Story superstar import changed stats / health"""
        if self.prog_apply:
            p = self.slot()["progress"]
            with self.app.changes.quiet():
                for k, w in self.stats.items():
                    w.set(p["stats"][k])
                self._dur_changed()
                self.health.set(p["health"])


class StoryPage(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, style="TFrame")
        self.app = app
        self.views = {}
        self.nb = LazyNotebook(self)
        self.nb.pack(fill="both", expand=True)
        for n, s in enumerate(app.doc.model["story_slots"]):
            label = f"Story save {n + 1}" + (f": {s['caw'].get('name')}" if s.get("in_use") else " (empty)")
            self.nb.add_lazy(label, lambda f, n=n: self._build(f, n))

    def _build(self, frame, n):
        v = StorySlotView(frame, self.app, n)
        v.pack(fill="both", expand=True)
        self.views[n] = v

    def apply(self):
        for v in self.views.values():
            v.apply()

    def refresh_tab(self, n):
        s = self.app.doc.model["story_slots"][n]
        self.nb.tab(n, text=f"Story save {n + 1}" + (f": {s['caw'].get('name')}" if s.get("in_use") else " (empty)"))
        if n in self.views:
            self.views[n].refresh_progress()
