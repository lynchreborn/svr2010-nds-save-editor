"""Minimal stand-in for tkinter so the editor's UI code can run headless in tests.
Variables, traces, widget trees and combobox values are real; drawing is a no-op."""
TkVersion = 8.6
END = "end"


class TclError(Exception):
    pass


AFTER = []


class Variable:
    _default = ""

    def __init__(self, master=None, value=None, name=None):
        self._v = self._default if value is None else value
        self._cbs = []

    def get(self):
        return self._v

    def set(self, v):
        self._v = v
        for cb in list(self._cbs):
            cb("", "", "write")

    def trace_add(self, mode, cb):
        self._cbs.append(cb)
        return str(len(self._cbs))


class StringVar(Variable):
    def get(self):
        return "" if self._v is None else str(self._v)


class IntVar(Variable):
    _default = 0


class BooleanVar(Variable):
    _default = False

    def get(self):
        return bool(self._v)


class Misc:
    def __init__(self, master=None, *a, **kw):
        self.master = master
        self.children = []
        self._kw = dict(kw)
        self._packed = False
        if isinstance(master, Misc):
            master.children.append(self)

    NOOP = {"grid", "columnconfigure", "rowconfigure", "bind", "bind_all", "unbind_all", "place", "selection_clear",
            "focus_set", "yview_scroll", "yview_moveto", "itemconfigure", "tab", "select", "add_command",
            "add_cascade", "add_separator", "protocol", "title", "minsize", "option_add", "pack_propagate",
            "grid_propagate", "lift", "update_idletasks", "mainloop", "iconbitmap", "iconphoto", "event_generate",
            "delete", "insert", "heading", "column", "quit", "set", "grid_remove", "tk_setPalette"}

    def __getattr__(self, name):
        if name in Misc.NOOP:
            return lambda *a, **k: None
        raise AttributeError(f"{type(self).__name__} has no attribute {name!r} (not in the stub)")

    def configure(self, cnf=None, **kw):
        self._kw.update(kw)
    config = configure

    def cget(self, k):
        return self._kw.get(k, "")

    def __getitem__(self, k):
        return self._kw.get(k, "")

    def __setitem__(self, k, v):
        self._kw[k] = v

    def winfo_children(self):
        return list(self.children)

    def destroy(self):
        if isinstance(self.master, Misc) and self in self.master.children:
            self.master.children.remove(self)

    def register(self, fn, *a):
        return "cmd"

    def after(self, ms, fn=None, *a):
        AFTER.append((fn, a))
        return "after"

    def after_idle(self, fn, *a):
        fn(*a)

    def pack(self, **kw):
        self._packed = True
        return None

    def pack_forget(self):
        self._packed = False

    def state(self, s=None):
        return ()

    def index(self, what):
        return 0

    def yview(self, *a):
        return (0.0, 1.0)

    def geometry(self, g=None):
        return "1240x820"

    def create_window(self, *a, **k):
        return 1

    def bbox(self, *a):
        return (0, 0, 1, 1)


class Tk(Misc):
    def __init__(self, *a, **kw):
        super().__init__(None)


class Toplevel(Misc):
    pass


class Widget(Misc):
    pass


for _n in ("Frame", "Label", "Canvas", "Button", "Entry", "Scrollbar", "Checkbutton", "Listbox", "Text",
           "Spinbox", "LabelFrame", "PanedWindow"):
    globals()[_n] = type(_n, (Widget,), {})


class Menu(Widget):
    pass


class PhotoImage:
    def __init__(self, *a, **k):
        pass
