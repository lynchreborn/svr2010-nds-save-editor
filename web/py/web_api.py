"""The web editor's Python side. Runs in the browser (Pyodide) on top of the desktop editor's backend.py and
svr_save.py, unchanged, so both editors read and write saves the same way.

JavaScript calls dispatch(name, args_json) and gets a JSON string back: {"ok": result} or {"error": text}.
The JS side owns the model (the svr_save JSON dict) and sends it with every call that needs it; bytes travel
as base64. Only the standard library is used, so this module also runs (and is tested) in normal CPython.
"""
import base64
import io
import json
import os
import sys
import traceback

B = None                        # svr_editor.backend
S = None                        # svr_save
NAMES = None
NAMES_SOURCE = None
OPTS = None
DOC = None                      # the open backend.SaveDocument
WORK = "/tmp/svr_web"           # scratch folder for files handed to svr_save (it reads paths)


def _b64(data):
    return base64.b64encode(bytes(data)).decode("ascii")


def _unb64(text):
    return base64.b64decode(text or "")


def _scratch(name, data):
    os.makedirs(WORK, exist_ok=True)
    safe = "".join(ch for ch in os.path.basename(name or "file") if ch.isalnum() or ch in " ._-").strip() or "file"
    path = os.path.join(WORK, safe)
    with open(path, "wb") as f:
        f.write(data)
    return path


# -------------------------------------------------------------------------------------------- start-up

def init(root, names_csv=None):
    """root = folder holding lib/ and svr_editor/. names_csv = text of a user's own moves.csv (optional)."""
    global B, S, NAMES, NAMES_SOURCE, OPTS
    if root not in sys.path:
        sys.path.insert(0, root)
    from svr_editor import backend
    B = backend
    S = B.load_library(os.path.join(root, "lib"))
    NAMES, NAMES_SOURCE = None, None
    if names_csv:
        d = os.path.join(WORK, "names")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "moves.csv"), "w", encoding="utf-8") as f:
            f.write(names_csv)
        NAMES, src = B.load_names(d)
        if NAMES:
            NAMES_SOURCE = "your own moves.csv (About & Settings)"
    if not NAMES:
        NAMES, src = B.load_names()
        NAMES_SOURCE = "the bundled moves.csv" if NAMES else None
    OPTS = B.Options(NAMES)
    info = B.library_info()
    info["names_source"] = NAMES_SOURCE
    info["python"] = sys.version.split()[0]
    return {"info": info, "catalog": catalog()}


def _pairs(items):
    return [[k, lab] for k, lab in items]


def catalog():
    """every dropdown list the pages need, built once (keys of dicts are strings in JSON)"""
    o = OPTS
    attire_ts = list(S.UPPER_AREAS.items()) + list(S.LOWER_AREAS.items())

    def areas(table):
        out = []
        for t, (area, slot) in table.items():
            if not out or out[-1]["area"] != area:
                out.append({"area": area, "slots": []})
            kind = "top" if t == 0 else ("base" if slot == "base" else "part")
            out[-1]["slots"].append({"t": t, "slot": slot, "kind": kind})
        return out

    base_items, part_entries, metallic = {}, {}, {}
    for t, (_, slot) in attire_ts:
        if t == 0:
            continue
        ch = S.upper_choices(t)
        metallic[t] = [i for i in range(1, len(ch)) if o.is_metallic(t, i)]
        if slot == "base":
            base_items[t] = _pairs(o.base_items(t))
        else:
            part_entries[t] = [[k, lab, kind] for k, lab, kind in o.part_entries(t)]
    garments = _pairs(o.garment_items())
    garment_patterns, top_metallic = {}, {}
    for g in range(len(S.GARMENTS)):
        garment_patterns[g] = _pairs(o.garment_pattern_items(g))
        top_metallic[g] = [p for p, _ in garment_patterns[g] if o.top_metallic(g, p)]
    costume_bases, costume_patterns = {}, {}
    for key in S.COSTUME_MENUS:
        costume_bases[key] = _pairs(o.costume_base_items(key))
        costume_patterns[key] = {b: _pairs(o.costume_pattern_items(key, b)) for b, _ in o.costume_base_items(key)}
    moves = None
    moveset = None
    if S.MOVESET:
        # cat None = finisher (any move) -> "all"; cat 0 = a fixed slot that is shown, not edited
        moveset = [{"label": lab, "title": B.MOVE_LABELS.get(lab, lab), "cat": "all" if cat is None else cat}
                   for lab, cat in S.MOVESET]
        moves = {}
        for _, cat in S.MOVESET:
            if cat != 0:
                moves["all" if cat is None else cat] = _pairs(o.move_items(cat))
    return {
        "brands": _pairs(B.BRANDS),
        "default_colour": B.DEFAULT_COLOUR,
        "wrestlers": _pairs(o.wrestler_items()),
        "head": [{"field": f, "has_none": bool(has_none), "colour": f != "face", "items": _pairs(o.head_items(f))}
                 for f, (_, has_none, _) in S.HEAD_MENUS.items()],
        "upper_areas": areas(S.UPPER_AREAS),
        "lower_areas": areas(S.LOWER_AREAS),
        "base_items": base_items,
        "part_entries": part_entries,
        "metallic": metallic,
        "garments": garments,
        "garment_patterns": garment_patterns,
        "top_metallic": top_metallic,
        "costume_bases": costume_bases,
        "costume_patterns": costume_patterns,
        "animals": _pairs(o.animal_items()),
        "moveset": moveset,
        "moves": moves,
        "paint_folders": list(S.PAINT_FOLDERS),
    }


# -------------------------------------------------------------------------------------------- the save

def _state():
    d = DOC
    return {"model": d.model, "kind": d.kind, "crc_ok": d.crc_ok, "checks": [[n, bool(ok)] for n, ok in d.checks],
            "size": d.size}


def open_save(name, data_b64):
    global DOC
    data = _unb64(data_b64)
    path = _scratch(name, data)
    DOC = B.SaveDocument.open(path, NAMES)
    st = _state()
    st["name"] = name
    return st


def _doc_with(model):
    if DOC is None:
        raise B.SvrError("No save is open.")
    DOC.model = model
    return DOC


def validate(model):
    _, _, notes = _doc_with(model).build()
    return {"notes": notes}


def save(model, fmt, name):
    """the bytes of the save in fmt ('dsv' / 'sav'). Like the desktop editor's write(): afterwards the model is
    re-read from exactly those bytes, so what you see is what was written."""
    global DOC
    doc = _doc_with(model)
    data, notes, raw, foot = doc.file_bytes(fmt)
    path = _scratch(name, data)
    DOC = B.SaveDocument.open(path, NAMES)
    st = _state()
    st["name"] = name
    return {"data": _b64(data), "notes": notes, "state": st}


def summary(model):
    sm = B.summary(model)
    return sm


def story_info(slot):
    info = B.story_info(slot)
    ranks = info.get("gym_rankings")
    if ranks:
        info["gym_rankings"] = {g: [list(a), list(b)] for g, (a, b) in ranks.items()}
    return info


def condition(health, other_health, durability):
    icon, text = B.condition(int(health), other_health, int(durability))
    return {"icon": icon, "text": text, "full": B.health_full(durability)}


# -------------------------------------------------------------------------------------------- superstars

def caw_export(caw, fmt):
    """fmt 'json' or 'cas' -> file bytes (base64) + notes. Same files as the desktop editor writes."""
    rec, notes = B.caw_record(caw)
    if fmt == "cas":
        data = rec
    else:
        mini = {"format": S.CAW_FORMAT, "format_version": S.FORMAT_VERSION, "help": S.CAW_HELP,
                "caw": S.caw_to_json(rec, NAMES)}
        buf = io.StringIO()
        S.dump_json(mini, buf)
        data = buf.getvalue().encode("utf-8")
    return {"data": _b64(data), "notes": notes}


def caw_import(name, data_b64):
    path = _scratch(name, _unb64(data_b64))
    caw, notes = B.read_caw_file(path, NAMES)
    return {"caw": caw, "notes": notes}


# -------------------------------------------------------------------------------------------- dispatch

CALLS = {
    "init": init, "open": open_save, "validate": validate, "save": save, "summary": summary,
    "story_info": story_info, "condition": condition, "caw_export": caw_export, "caw_import": caw_import,
}


def dispatch(name, args_json):
    try:
        args = json.loads(args_json) if args_json else {}
        fn = CALLS[name]
        return json.dumps({"ok": fn(**args)})
    except Exception as e:                       # every failure goes back to JS as a message, never a hang
        if B is not None and isinstance(e, B.SvrError):
            return json.dumps({"error": str(e)})
        return json.dumps({"error": f"{type(e).__name__}: {e}", "crash": traceback.format_exc()})
