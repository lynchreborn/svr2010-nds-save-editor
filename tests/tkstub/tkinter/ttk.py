from . import Misc, Widget, TclError  # noqa: F401


class Style:
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, n):
        return lambda *a, **k: None


for _n in ("Frame", "Label", "Button", "Checkbutton", "Entry", "Spinbox", "Scrollbar", "Separator",
           "Treeview", "Progressbar", "Radiobutton", "LabelFrame"):
    globals()[_n] = type(_n, (Widget,), {})


class Combobox(Widget):
    pass


class Notebook(Widget):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._tabs = []

    def add(self, child, **kw):
        self._tabs.append((child, kw))

    def tabs(self):
        return [t for t, _ in self._tabs]
