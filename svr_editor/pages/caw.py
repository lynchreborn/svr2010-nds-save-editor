"""Created Superstar (CAW) editor. One CawEditor per CAW record: the 3 Originals and the 3 Story CAWs."""
import copy
import os
import tkinter as tk
from tkinter import ttk

from .. import backend as B
from .. import theme as T
from ..widgets import Choice, IntField, LazyNotebook, ScrollFrame, Section, TextField

RAW = Choice.UNLISTED
COLOUR_KEYS = (("tone", "Tone"), ("brightness", "Brightness"), ("brilliance", "Brilliance"))


def nice(s):
    return s.replace("_", " ").title().replace("Part1", "Part 1").replace("Part2", "Part 2")


class ColourFields:
    def __init__(self, grid, row, col, changes):
        self.fields = {}
        for i, (k, _) in enumerate(COLOUR_KEYS):
            f = IntField(grid, 1, 64, changes, width=4)
            f.grid(row=row, column=col + i, padx=4, pady=3)
            self.fields[k] = f

    def load(self, colour):
        c = colour or B.DEFAULT_COLOUR
        for k, f in self.fields.items():
            f.set(c.get(k, B.DEFAULT_COLOUR[k]))

    def get(self):
        return {k: f.get() for k, f in self.fields.items()}

    def enable(self, on):
        for f in self.fields.values():
            f.enable(on)


class PartRow:
    """one attire / head / costume field: dropdown(s) + colour.
    kind: head, base (limb/trunks base pattern), top (garment + pattern), part, costume, animal"""

    def __init__(self, ed, grid, r, title, kind, obj, t=None, field=None, ckey=None, colour=True, on_select=None):
        self.ed, self.kind, self.obj, self.t, self.field, self.ckey = ed, kind, obj, t, field, ckey
        self.on_select = on_select
        ed.part_rows.append(self)
        o = ed.opts
        ch = ed.changes
        ttk.Label(grid, text=title, style="Panel.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)
        self.c1 = Choice(grid, changes=ch, width=36, on_select=self._picked1)
        self.c1.grid(row=r, column=1, sticky="ew", pady=3)
        self.c2 = None
        if kind == "head":
            self.c1.set_items(o.head_items(field))
        elif kind == "base":
            self.c1.set_items(o.base_items(t))
        elif kind == "top":
            self.c1.set_items(o.garment_items())
            self.c1.box.configure(width=22)
        elif kind == "part":
            self.entries = o.part_entries(t)
            self.c1.set_items([(k, lab) for k, lab, _ in self.entries])
        elif kind == "costume":
            self.c1.set_items(o.costume_base_items(ckey))
            self.c1.box.configure(width=22)
        elif kind == "animal":
            self.c1.set_items(o.animal_items())
        if kind in ("top", "costume"):
            self.c2 = Choice(grid, changes=ch, width=30, on_select=lambda k: self._update_colour())
            self.c2.grid(row=r, column=2, sticky="ew", padx=(6, 0), pady=3)
        self.colour = ColourFields(grid, r, 3, ch) if colour else None
        self.load(obj)

    # --- model -> widgets
    def load(self, obj):
        self.obj = obj
        k = self.kind
        raw = "raw_id" in obj
        if raw:
            self.c1.set(RAW, f"(not in the menu: id {obj['raw_id']}) - kept as is")
        elif k in ("head", "part", "animal"):
            self.c1.set(obj.get("menu", 0))
        elif k == "base":
            self.c1.set(obj.get("pattern", 0))
        elif k == "top":
            g = obj.get("garment", 0)
            self.c1.set(g)
            self.c2.set_items(self.ed.opts.garment_pattern_items(g), keep=False)
            if g:
                self.c2.set(obj.get("pattern", 1))
        elif k == "costume":
            b = obj.get("base", 0)
            self.c1.set(b)
            self.c2.set_items(self.ed.opts.costume_pattern_items(self.ckey, b), keep=False)
            if b:
                self.c2.set(obj.get("pattern", 1))
        if self.colour:
            self.colour.load(obj.get("colour"))
        self._update_colour()

    def _picked1(self, key):
        if self.kind == "top":
            items = self.ed.opts.garment_pattern_items(key or 0)
            self.c2.set_items(items)
            if items and self.c2.get() is None:
                self.c2.set(items[0][0])
        elif self.kind == "costume":
            items = self.ed.opts.costume_pattern_items(self.ckey, key or 0)
            self.c2.set_items(items)
            if items and self.c2.get() is None:
                self.c2.set(items[0][0])
        self._update_colour()
        if self.on_select:
            self.on_select(self)

    def is_none(self):
        k = self.c1.get()
        if k == RAW:
            return False
        if self.kind in ("part", "animal", "costume"):
            return k == 0
        if self.kind == "head":
            return B.S.HEAD_MENUS[self.field][1] and k == 0
        return False                       # bases keep a colour even on None (bare skin)

    def _update_colour(self):
        if self.c2 is not None:
            self.c2.enable(self.c1.get() not in (0, RAW, None))
        if self.colour:
            self.colour.enable(not self.is_none())

    def part_kind(self):
        """'paint' / 'item' / None for a part row (for the Part 1 / Part 2 rule)"""
        k = self.c1.get()
        if k == RAW:
            pid = int(self.obj["raw_id"], 16)
            return "paint" if B.S._folder(pid) in B.S.PAINT_FOLDERS else "item"
        for key, _, kind in self.entries:
            if key == k:
                return kind
        return None

    def filter_for(self, other_kind):
        """the game's menu filter: the other slot holds paint -> offer items only, and the other way round"""
        cur = self.c1.get()
        items = [(k, lab) for k, lab, kind in self.entries if other_kind is None or kind is None or kind != other_kind]
        self.c1.set_items(items, keep=False)
        if cur == RAW:
            self.c1.set(RAW, f"(not in the menu: id {self.obj['raw_id']}) - kept as is")
        elif cur is not None:             # an existing two-of-a-kind stays selectable rather than vanishing
            self.c1.set(cur, next((lab for k, lab, _ in self.entries if k == cur), None))

    # --- widgets -> model
    def value(self):
        k = self.kind
        key = self.c1.get()
        col = self.colour.get() if self.colour else (self.obj.get("colour") or dict(B.DEFAULT_COLOUR))
        if key == RAW or key is None:
            o = copy.deepcopy(self.obj)
            if "colour" in o:
                o["colour"] = col
            return o
        if k == "head":
            if self.is_none():
                return {"menu": 0}
            return {"menu": key, "colour": col}
        if k == "base":
            return {"pattern": key, "colour": col}
        if k == "top":
            return {"garment": key, "colour": col} if key == 0 else {"garment": key, "pattern": self.c2.get() or 1,
                                                                     "colour": col}
        if k == "part" or k == "animal":
            return {"menu": 0} if key == 0 else {"menu": key, "colour": col}
        if k == "costume":
            return {"base": 0} if key == 0 else {"base": key, "pattern": self.c2.get() or 1, "colour": col}
        raise ValueError(k)


class CawEditor(ttk.Frame):
    """caw = the model dict of one CAW (edited in place by apply()). show_stats False for Story CAWs."""

    def __init__(self, parent, app, caw, show_stats=True):
        super().__init__(parent, style="TFrame")
        self.app, self.caw, self.show_stats = app, caw, show_stats
        self.opts, self.changes = app.opts, app.changes
        self.appliers = []
        self.part_rows = []
        self.nb = LazyNotebook(self)
        self.nb.pack(fill="both", expand=True)
        for title, fn in (("Profile", self._profile), ("Body & Head", self._body_head),
                          ("Upper Body", lambda f: self._attire(f, "upper_body", B.S.UPPER_AREAS)),
                          ("Lower Body", lambda f: self._attire(f, "lower_body", B.S.LOWER_AREAS)),
                          ("Costume", self._costume), ("Moves", self._moves)):
            self.nb.add_lazy(title, lambda f, fn=fn: self._scrolled(f, fn))

    def _scrolled(self, frame, fn):
        sf = ScrollFrame(frame)
        sf.pack(fill="both", expand=True)
        inner = ttk.Frame(sf.body, padding=(0, 12, 12, 12))
        inner.pack(fill="both", expand=True)
        with self.changes.quiet():
            fn(inner)

    def apply(self):
        for fn in self.appliers:
            fn(self.caw)

    # --- tabs -----------------------------------------------------------------------------------
    def _profile(self, f):
        c = self.caw
        sec = Section(f, "Identity", "Name, brand, entrance and theme music.").pack()
        g = sec.body
        g.columnconfigure(1, weight=1)
        name = TextField(g, 10, self.changes, width=30)
        name.set(c.get("name", ""))
        ttk.Label(g, text="Name", style="Panel.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 14), pady=4)
        name.grid(row=0, column=1, sticky="w", pady=4)
        ttk.Label(g, text="10 characters max (all that's known to be safe)", style="Muted.TLabel").grid(
            row=0, column=2, sticky="w", padx=10)
        brand = Choice(g, B.BRANDS, self.changes, width=20)
        brand.set(c.get("brand"), f"(unknown brand {c.get('brand')})")
        ttk.Label(g, text="Brand", style="Panel.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        brand.grid(row=1, column=1, sticky="w", pady=4)
        wl = self.opts.wrestler_items()
        ent = Choice(g, wl, self.changes, width=30)
        mus = Choice(g, wl, self.changes, width=30)
        ent.set(c["entrance"]["id"] if isinstance(c["entrance"], dict) else c["entrance"])
        mus.set(c["music"]["id"] if isinstance(c["music"], dict) else c["music"])
        for r, (lab, w) in enumerate((("Entrance", ent), ("Music", mus)), start=2):
            ttk.Label(g, text=lab, style="Panel.TLabel").grid(row=r, column=0, sticky="w", pady=4)
            w.grid(row=r, column=1, sticky="w", pady=4)
        ttk.Label(g, text="0-29 = a roster superstar's, 30 = Original (the CAW default)", style="Muted.TLabel").grid(
            row=3, column=2, sticky="w", padx=10)

        stats = {}
        if self.show_stats:
            sec = Section(f, "Attributes", "0-10 bars each. The game doesn't enforce the point budget; "
                                         "values above 10 break the bar display, so they're not allowed.").pack()
            for i, key in enumerate(("durability", "power", "submission", "speed")):
                ttk.Label(sec.body, text=key.title(), style="Panel.TLabel").grid(row=0, column=2 * i, padx=(0, 8))
                stats[key] = IntField(sec.body, 0, 10, self.changes, width=4)
                stats[key].set(c["stats"][key])
                stats[key].grid(row=0, column=2 * i + 1, padx=(0, 24))

        def apply(c):
            c["name"] = name.get()
            if brand.get() != RAW:
                c["brand"] = brand.get()
            c["entrance"] = {"id": ent.get()}
            c["music"] = {"id": mus.get()}
            for k, w in stats.items():
                c["stats"][k] = w.get()
        self.appliers.append(apply)

    def _body_head(self, f):
        c = self.caw
        b = c["body"]
        sec = Section(f, "Body", "Changing the body type also switches the bare-skin pieces, like the game does.").pack()
        g = sec.body
        bt = Choice(g, [(i, f"Body type {i}") for i in range(1, 6)], self.changes, width=16)
        bt.set(b["body_type"])
        ht = IntField(g, 1, 8, self.changes, width=4)
        ht.set(b["height"])
        ttk.Label(g, text="Body type", style="Panel.TLabel").grid(row=0, column=0, sticky="w", pady=4, padx=(0, 14))
        bt.grid(row=0, column=1, sticky="w")
        ttk.Label(g, text="Height (1-8)", style="Panel.TLabel").grid(row=0, column=2, sticky="w", padx=(30, 10))
        ht.grid(row=0, column=3, sticky="w")
        ttk.Label(g, text="Skin colour", style="Panel.TLabel").grid(row=1, column=0, sticky="w", pady=(10, 4))
        skin = {}
        for i, (k, lab) in enumerate(COLOUR_KEYS):
            ttk.Label(g, text=lab, style="Muted.TLabel").grid(row=1, column=1 + 2 * i, sticky="e", padx=(0 if i == 0 else 20, 6),
                                                             pady=(10, 4))
            skin[k] = IntField(g, 1, 64, self.changes, width=4)
            skin[k].set(b["skin"][k])
            skin[k].grid(row=1, column=2 + 2 * i, sticky="w", pady=(10, 4))

        sec = Section(f, "Head", "Items marked [needs Extras N] only show in the game's menu once that card is "
                                 "obtained. Face has no colour menu in the game, so its stored colour is kept.").pack()
        g = self._grid_heads(sec.body, ("Item", ""))
        rows = []
        for r, (field, (t, _, _)) in enumerate(B.S.HEAD_MENUS.items(), start=1):
            rows.append(PartRow(self, g, r, nice(field), "head", c["head"][field], field=field,
                                colour=field != "face"))

        def apply(c):
            b = c["body"]
            b["body_type"] = bt.get()
            b["height"] = ht.get()
            b["skin"] = {k: w.get() for k, w in skin.items()}
            for row in rows:
                c["head"][row.field] = row.value()
        self.appliers.append(apply)

    def _grid_heads(self, parent, cols):
        g = parent
        g.columnconfigure(1, weight=1)
        heads = ["", cols[0], cols[1], "Tone", "Brightness", "Brilliance"]
        for i, h in enumerate(heads):
            ttk.Label(g, text=h, style="Muted.TLabel").grid(row=0, column=i, sticky="w" if i < 3 else "")
        return g

    def _attire(self, f, sec_key, areas):
        c = self.caw
        by_area = {}
        for t, (area, slot) in areas.items():
            by_area.setdefault(area, []).append((t, slot))
        ttk.Label(f, text="Base = the pattern on the skin (None = bare skin). Part 1 and Part 2 hold one body paint "
                          "or logo and one item (pad, band, boots...), like the game's menus allow. "
                          "Right / left are the superstar's own.",
                  style="MutedBg.TLabel", wraplength=860, justify="left").pack(anchor="w", pady=(0, 10))
        rows = []
        for area, slots in by_area.items():
            sec = Section(f, nice(area)).pack()
            g = self._grid_heads(sec.body, ("Item / pattern", "Pattern" if area == "top" else ""))
            hint = ttk.Label(sec.body, text="", style="Warn.TLabel")
            hint.grid(row=10, column=0, columnspan=6, sticky="w")
            group = {}
            for r, (t, slot) in enumerate(slots, start=1):
                obj = c[sec_key][area][slot]
                kind = "top" if t == 0 else ("base" if slot == "base" else "part")
                row = PartRow(self, g, r, nice(slot), kind, obj, t=t,
                              on_select=lambda rw, gr=group, h=hint: self._area_changed(gr, h))
                row.area, row.slot, row.sec = area, slot, sec_key
                group[slot] = row
                rows.append(row)
            self._area_changed(group, hint)

        def apply(c):
            for row in rows:
                c[row.sec][row.area][row.slot] = row.value()
        self.appliers.append(apply)

    def _area_changed(self, group, hint):
        p1, p2 = group.get("part1"), group.get("part2")
        if p1 and p2:
            p1.filter_for(p2.part_kind())
            p2.filter_for(p1.part_kind())
        base = group["base"]
        msgs = []
        if base.kind == "top":
            metallic = self.opts.top_metallic(base.c1.get(), base.c2.get())
        else:
            metallic = self.opts.is_metallic(base.t, base.c1.get())
        if metallic and any(r.c1.get() not in (0, None) for r in (p1, p2) if r):
            msgs.append("Metallic base: the game keeps these parts but doesn't draw them.")
        if p1 and p2 and p1.part_kind() and p1.part_kind() == p2.part_kind():
            msgs.append("Part 1 and Part 2 are the same kind; the game's menus never allow that (untested in game).")
        hint.configure(text="  ".join(msgs))

    def _costume(self, f):
        c = self.caw
        sec = Section(f, "Costume", "Upper costume and Full Pants are picked in two steps, base then pattern. "
                                    "Full Pants hides the trunks in game (they stay in the save).").pack()
        g = self._grid_heads(sec.body, ("Base", "Pattern"))
        up = PartRow(self, g, 1, "Upper costume", "costume", c["costume"]["upper"], ckey="upper")
        lo = PartRow(self, g, 2, "Full Pants", "costume", c["costume"]["lower"], ckey="lower")
        an = PartRow(self, g, 3, "Animal costume", "animal", c["costume"]["animal"])

        def apply(c):
            c["costume"]["upper"] = up.value()
            c["costume"]["lower"] = lo.value()
            c["costume"]["animal"] = an.value()
        self.appliers.append(apply)

    def _moves(self, f):
        c = self.caw
        mv = c["moves"]
        sec = Section(f, "Moveset", "Each slot offers the moves of its own category; finishers take any move. "
                                    "Names come from moves.csv.").pack()
        g = sec.body
        g.columnconfigure(1, weight=1)
        widgets = {}
        if not B.S.MOVESET:                       # svr_tables.py missing: raw numbers only
            ttk.Label(g, text="svr_tables.py couldn't be loaded, so moves are shown as raw numbers.",
                      style="Warn.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
            for r, (k, v) in enumerate(mv.items(), start=1):
                ttk.Label(g, text=k, style="Panel.TLabel").grid(row=r, column=0, sticky="w")
                w = IntField(g, 0, 0xFFFF, self.changes, width=7)
                w.set(v)
                w.grid(row=r, column=1, sticky="w", pady=2)
                widgets[k] = w
        else:
            for r, (label, cat) in enumerate(B.S.MOVESET):
                ttk.Label(g, text=B.MOVE_LABELS.get(label, label), style="Panel.TLabel").grid(
                    row=r, column=0, sticky="w", padx=(0, 14), pady=3)
                v = mv.get(label)
                if cat == 0:
                    ttk.Label(g, text=str(v), style="Muted.TLabel").grid(row=r, column=1, sticky="w")
                    continue
                w = Choice(g, self.opts.move_items(cat), self.changes, width=52)
                key = B.move_code(v)
                w.set(key, f"{v}  (unnamed)")
                w.grid(row=r, column=1, sticky="ew", pady=3)
                widgets[label] = w

        def apply(c):
            for k, w in widgets.items():
                c["moves"][k] = w.get()
        self.appliers.append(apply)


class CawSlotView(ttk.Frame):
    """one CAW slot with Export / Import. kind 'original' (caw_slots[n]) or 'story' (story_slots[n].caw)."""

    def __init__(self, parent, app, kind, n):
        super().__init__(parent, style="TFrame", padding=(0, 10, 0, 0))
        self.app, self.kind, self.n = app, kind, n
        self.editor = None
        self.build()

    # model access
    def _slot(self):
        m = self.app.doc.model
        return m["caw_slots"][self.n] if self.kind == "original" else m["story_slots"][self.n]

    def caw(self):
        s = self._slot()
        if self.kind == "original":
            return s if s.get("in_use") else None
        return s.get("caw") if s.get("in_use") else None

    def caw_with_stats(self):
        c = self.caw()
        if c is None:
            return None
        c = {k: v for k, v in c.items() if k not in ("slot", "in_use")}
        if self.kind == "story":
            c["stats"] = dict(self._slot()["progress"]["stats"])
        return c

    def title(self):
        c = self.caw()
        base = f"Original {self.n + 1}" if self.kind == "original" else f"Story save {self.n + 1}"
        return f"{base}  -  {c.get('name') or '(no name)'}" if c else f"{base}  -  empty"

    def build(self):
        for w in self.winfo_children():
            w.destroy()
        bar = ttk.Frame(self, style="TFrame")
        bar.pack(fill="x", pady=(0, 8))
        c = self.caw()
        ttk.Label(bar, text=self.title(), style="TLabel", font=self.app.fonts["h2"]).pack(side="left")
        ttk.Button(bar, text="Import...", command=self.import_caw).pack(side="right")
        ttk.Button(bar, text="Export...", command=self.export_caw,
                   state="normal" if c else "disabled").pack(side="right", padx=6)
        if c is None:
            sec = Section(self, "Empty slot", "There's no superstar here. Import a .json or .cas file to put one "
                                             "in, or create one in the game." if self.kind == "original" else
                                             "This Story save hasn't been started.").pack()
            if self.kind == "story":
                return
            ttk.Button(sec.body, text="Import a superstar...", style="Accent.TButton",
                       command=self.import_caw).pack(anchor="w")
            return
        self.editor = CawEditor(self, self.app, c, show_stats=self.kind == "original")
        self.editor.pack(fill="both", expand=True)

    def apply(self):
        if self.editor:
            self.editor.apply()

    def export_caw(self):
        self.app.apply_all()
        c = self.caw_with_stats()
        name = (c.get("name") or f"caw{self.n + 1}").strip() or "caw"
        safe = "".join(ch for ch in name if ch.isalnum() or ch in " _-").strip() or "caw"
        path = self.app.ask_save(title="Export superstar", initialfile=safe,
                                 filetypes=[("CAW JSON (editable)", "*.json"), ("CAW raw record", "*.cas")],
                                 defaultextension=".json")
        if not path:
            return
        try:
            notes = B.export_caw(c, path, self.app.names)
        except B.SvrError as e:
            return self.app.error("Export failed", str(e))
        self.app.status(f"Exported {name} to {os.path.basename(path)}")
        self.app.show_notes(notes)

    def import_caw(self):
        path = self.app.ask_open(title="Import superstar",
                                 filetypes=[("Superstar files", "*.json *.cas"), ("CAW JSON", "*.json"),
                                            ("CAW raw record", "*.cas"), ("All files", "*.*")])
        if not path:
            return
        try:
            caw, notes = B.read_caw_file(path, self.app.names)
        except B.SvrError as e:
            return self.app.error("Import failed", str(e))
        self.put(caw, notes, os.path.basename(path))

    def put(self, caw, notes=(), source=""):
        old = self.caw()
        if old and not self.app.confirm("Replace superstar?",
                                        f"Replace '{old.get('name')}' with '{caw.get('name')}' from {source}?"):
            return False
        self.app.apply_all()
        m = self.app.doc.model
        if self.kind == "original":
            m["caw_slots"][self.n] = {"slot": self.n + 1, "in_use": True, **caw}
        else:
            s = m["story_slots"][self.n]
            stats = caw.pop("stats")
            if self.app.confirm("Story stats", "Use the imported superstar's attributes "
                                               f"(Durability {stats['durability']}, Power {stats['power']}, "
                                               f"Submission {stats['submission']}, Speed {stats['speed']}) for this "
                                               "Story save?\n\nNo keeps the Story save's own trained attributes."):
                s["progress"]["stats"] = stats
                full = B.health_full(stats["durability"])
                s["progress"]["health"] = min(s["progress"]["health"], full)
            s["caw"] = caw
        self.app.changes.changed()
        self.build()
        self.app.slot_replaced(self.kind, self.n)
        self.app.status(f"Imported '{caw.get('name')}'" + (f" from {source}" if source else ""))
        self.app.show_notes(notes)
        return True


class CawPage(ttk.Frame):
    """the Created Superstars page: Original 1-3 as tabs"""

    def __init__(self, parent, app):
        super().__init__(parent, style="TFrame")
        self.app = app
        self.views = {}
        self.nb = LazyNotebook(self)
        self.nb.pack(fill="both", expand=True)
        for n in range(3):
            s = app.doc.model["caw_slots"][n]
            label = f"Original {n + 1}" + (f": {s.get('name')}" if s.get("in_use") else " (empty)")
            self.nb.add_lazy(label, lambda f, n=n: self._build(f, n))

    def _build(self, frame, n):
        v = CawSlotView(frame, self.app, "original", n)
        v.pack(fill="both", expand=True)
        self.views[n] = v

    def apply(self):
        for v in self.views.values():
            v.apply()

    def refresh_tab(self, n):
        s = self.app.doc.model["caw_slots"][n]
        self.nb.tab(n, text=f"Original {n + 1}" + (f": {s.get('name')}" if s.get("in_use") else " (empty)"))
