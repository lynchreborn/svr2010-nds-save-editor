"""Small reusable widgets: scrollable page, section panel, number field, keyed dropdown, lazy tabs."""
import sys
import tkinter as tk
from tkinter import ttk

from . import theme as T


class Changes:
    """one per window: widgets call changed(); loading code wraps itself in quiet()"""

    def __init__(self, callback=None):
        self.callback = callback
        self._quiet = 0

    def changed(self, *_):
        if not self._quiet and self.callback:
            self.callback()

    def quiet(self):
        changes = self

        class _Q:
            def __enter__(self):
                changes._quiet += 1

            def __exit__(self, *a):
                changes._quiet -= 1
        return _Q()


class ScrollFrame(ttk.Frame):
    """a vertically scrolling area; put children in .body"""

    def __init__(self, parent, bg=T.BG, **kw):
        super().__init__(parent, **kw)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.body = ttk.Frame(self.canvas, style="TFrame" if bg == T.BG else "Panel.TFrame")
        self._win = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.bar.grid(row=0, column=1, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))

    def scroll(self, units):
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(units, "units")

    def to_top(self):
        self.canvas.yview_moveto(0)


def route_wheel(event):
    """one mouse-wheel handler for the whole window: scroll the ScrollFrame under the pointer.
    Bound with bind_all by the app; dropdowns and number fields forward here instead of changing value."""
    try:
        w = event.widget.winfo_containing(event.x_root, event.y_root)
    except (AttributeError, KeyError, tk.TclError):
        return None
    if w is None or str(w).endswith(".popdown.f.l"):      # an open dropdown list scrolls itself
        return None
    if getattr(event, "num", None) in (4, 5):
        units = -3 if event.num == 4 else 3
    else:
        units = -3 if event.delta > 0 else 3
    while w is not None:
        if isinstance(w, ScrollFrame):
            w.scroll(units)
            return "break"
        w = getattr(w, "master", None)
    return None


def no_wheel_change(widget):
    """stop ttk's 'mouse wheel changes the value' and scroll the page instead"""
    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        widget.bind(seq, lambda e: (route_wheel(e), "break")[1])


class Section(ttk.Frame):
    """a rounded-looking panel with a title, like the cards in the mock-up; children go in .body"""

    def __init__(self, parent, title=None, subtitle=None, **kw):
        outer = tk.Frame(parent, bg=T.BORDER, bd=0)       # 1px border
        super().__init__(outer, style="Panel.TFrame", padding=(18, 14))
        super().pack(fill="both", expand=True, padx=1, pady=1)
        self.outer = outer
        if title:
            ttk.Label(self, text=title, style="H2.TLabel").pack(anchor="w")
        if subtitle:
            ttk.Label(self, text=subtitle, style="Muted.TLabel", wraplength=820, justify="left").pack(
                anchor="w", pady=(2, 0))
        self.body = ttk.Frame(self, style="Panel.TFrame")
        self.body.pack(fill="both", expand=True, pady=(10 if title or subtitle else 0, 0))

    def pack(self, **kw):
        kw.setdefault("fill", "x")
        kw.setdefault("pady", (0, 14))
        self.outer.pack(**kw)
        return self

    def grid(self, **kw):
        self.outer.grid(**kw)
        return self


class IntField(ttk.Frame):
    """whole-number field with arrows, kept inside lo..hi"""

    def __init__(self, parent, lo, hi, changes=None, width=6, on_change=None, style_bg="Panel"):
        super().__init__(parent, style=f"{style_bg}.TFrame" if style_bg else "TFrame")
        self.lo, self.hi = lo, hi
        self.var = tk.StringVar(value=str(lo))
        self._changes = changes
        self._on_change = on_change
        vcmd = (self.register(self._valid), "%P")
        self.spin = ttk.Spinbox(self, from_=lo, to=hi, textvariable=self.var, width=width, increment=1,
                                validate="key", validatecommand=vcmd)
        self.spin.pack(fill="x")
        self.spin.bind("<FocusOut>", lambda e: self.set(self.get()))
        no_wheel_change(self.spin)
        self.var.trace_add("write", self._written)

    def _valid(self, text):
        return text == "" or (text.isdigit() and len(text) <= len(str(self.hi)))

    def _written(self, *_):
        if self._changes:
            self._changes.changed()
        if self._on_change:
            self._on_change(self.get())

    def get(self):
        try:
            v = int(self.var.get())
        except (ValueError, tk.TclError):
            return self.lo
        return max(self.lo, min(self.hi, v))

    def set(self, v):
        v = max(self.lo, min(self.hi, int(v)))
        if self.var.get() != str(v):
            self.var.set(str(v))

    def set_range(self, lo, hi):
        self.lo, self.hi = lo, hi
        self.spin.configure(from_=lo, to=hi)
        self.set(self.get())

    def enable(self, on=True):
        self.spin.state(["!disabled"] if on else ["disabled"])


class Choice(ttk.Frame):
    """read-only dropdown over (key, label) items; get()/set() use keys"""

    UNLISTED = "__unlisted__"

    def __init__(self, parent, items=(), changes=None, width=34, on_select=None, style_bg="Panel"):
        super().__init__(parent, style=f"{style_bg}.TFrame" if style_bg else "TFrame")
        self.var = tk.StringVar()
        self.box = ttk.Combobox(self, textvariable=self.var, state="readonly", width=width, height=18)
        self.box.pack(fill="x")
        self._changes = changes
        self._on_select = on_select
        self._keys, self._labels, self._by_label = [], [], {}
        self.box.bind("<<ComboboxSelected>>", self._selected)
        no_wheel_change(self.box)          # scrolling past a dropdown mustn't change its value
        self.set_items(items)

    def set_items(self, items, keep=True):
        cur = self.get() if keep else None
        self._keys, self._labels, self._by_label = [], [], {}
        for k, lab in items:
            if lab in self._by_label:          # labels must be unique to map back to keys
                lab = f"{lab} ({k})"
            self._keys.append(k)
            self._labels.append(lab)
            self._by_label[lab] = k
        self.box.configure(values=self._labels)
        if cur is not None and cur in self._keys:
            self.set(cur)
        elif keep and cur is not None:
            self.var.set("")

    def _selected(self, _=None):
        self.box.selection_clear()
        if self._changes:
            self._changes.changed()
        if self._on_select:
            self._on_select(self.get())

    def get(self):
        return self._by_label.get(self.var.get())

    def set(self, key, unlisted_label=None):
        """select key; a key not in the list is added as an extra entry so it isn't lost"""
        if key not in self._keys:
            lab = unlisted_label or f"(not in the menu: {key})"
            self._keys.append(key)
            self._labels.append(lab)
            self._by_label[lab] = key
            self.box.configure(values=self._labels)
        self.var.set(self._labels[self._keys.index(key)])

    def select(self, key):
        """set + fire the selection callback (as if the user picked it)"""
        self.set(key)
        self._selected()

    def keys(self):
        return list(self._keys)

    def enable(self, on=True):
        self.box.configure(state="readonly" if on else "disabled")


class TextField(ttk.Frame):
    """single-line text limited to max_units UTF-16 code units (the game stores UTF-16)"""

    def __init__(self, parent, max_units=10, changes=None, width=24):
        super().__init__(parent, style="Panel.TFrame")
        self.max_units = max_units
        self.var = tk.StringVar()
        vcmd = (self.register(self._valid), "%P")
        self.entry = ttk.Entry(self, textvariable=self.var, width=width, validate="key", validatecommand=vcmd)
        self.entry.pack(fill="x")
        if changes:
            self.var.trace_add("write", changes.changed)

    def _valid(self, text):
        return len(text.encode("utf-16-le")) // 2 <= self.max_units and "\0" not in text

    def get(self):
        return self.var.get()

    def set(self, v):
        self.var.set(v)


class LazyNotebook(ttk.Notebook):
    """tabs whose contents are built the first time they're shown"""

    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self._lazy = []          # [frame, builder, built]
        self.bind("<<NotebookTabChanged>>", self._changed)

    def add_lazy(self, title, builder, style="TFrame", state="normal"):
        frame = ttk.Frame(self, style=style)
        self.add(frame, text=title, state=state)
        self._lazy.append([frame, builder, False])
        if len(self._lazy) == 1:
            self.after_idle(self._changed)
        return frame

    def _changed(self, _=None):
        try:
            cur = self.index("current")
        except tk.TclError:
            return
        if isinstance(cur, int) and 0 <= cur < len(self._lazy):
            self.build(cur)

    def build(self, i):
        tab = self._lazy[i]
        if not tab[2]:
            tab[2] = True
            tab[1](tab[0])

    def build_all(self):
        for i in range(len(self._lazy)):
            self.build(i)


def label(parent, text, style="Panel.TLabel", **kw):
    w = ttk.Label(parent, text=text, style=style, **kw)
    return w


def form_row(parent, row, text, widget, hint=None, col=0):
    """label | widget | hint on one grid row"""
    ttk.Label(parent, text=text, style="Panel.TLabel").grid(row=row, column=col, sticky="w", padx=(0, 14), pady=4)
    widget.grid(row=row, column=col + 1, sticky="ew", pady=4)
    if hint:
        ttk.Label(parent, text=hint, style="Muted.TLabel").grid(row=row, column=col + 2, sticky="w", padx=(10, 0))
    return widget
