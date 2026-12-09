NEXT = []      # tests push paths to return


def _ret(**kw):
    return NEXT.pop(0) if NEXT else ""


askopenfilename = asksaveasfilename = askdirectory = lambda **kw: _ret(**kw)
