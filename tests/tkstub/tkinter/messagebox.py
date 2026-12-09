LOG = []
ANSWERS = {"askyesno": True, "askyesnocancel": False}


def _rec(kind):
    def f(title="", message="", **kw):
        LOG.append((kind, title, message))
        return ANSWERS.get(kind)
    return f


for _k in ("showinfo", "showerror", "showwarning", "askyesno", "askyesnocancel", "askokcancel"):
    globals()[_k] = _rec(_k)
