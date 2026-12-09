"""Everything between the GUI and svr_save.py.

svr_save.py (plus svr_tables.py and moves.csv) lives in the lib/ folder and is loaded at runtime, so a
newer svr_save.py can be dropped in without rebuilding the .exe. The JSON dict svr_save exports is the
data model: the GUI edits named values in it and svr_save rebuilds the save from it, so every byte the
editor doesn't understand (raw / unknown blocks) is written back untouched.

No tkinter in here, so this module can be tested on its own.
"""
import contextlib
import copy
import importlib.util
import io
import json
import os
import re
import struct
import sys

# svr_save / svr_tables import these at runtime. They are imported here too so PyInstaller bundles them
# (it can't see imports inside a module that is loaded from a file path).
import argparse  # noqa: F401
import csv  # noqa: F401
import glob  # noqa: F401
import zlib  # noqa: F401

MIN_FORMAT_VERSION = 10          # the oldest svr_save.py this editor was written against
TESTED_FORMAT_VERSION = 10

S = None                         # the loaded svr_save module
LIB_DIR = None


class SvrError(Exception):
    """A problem the user can fix (bad file, value out of range...). The message is shown as is."""


# ---------------------------------------------------------------------------------------------------
# finding and loading lib/

def app_dir():
    """folder of the .exe (frozen) or of the repo (running from source)"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lib_candidates():
    out = []
    if os.environ.get("SVR_EDITOR_LIB"):
        out.append(os.environ["SVR_EDITOR_LIB"])
    out.append(os.path.join(app_dir(), "lib"))                      # next to the exe / repo: user override
    if hasattr(sys, "_MEIPASS"):
        out.append(os.path.join(sys._MEIPASS, "lib"))               # bundled copy (PyInstaller)
    return out


def load_library(folder=None):
    """import svr_save.py from lib/ (or folder). Raises SvrError with a readable reason."""
    global S, LIB_DIR
    folders = [folder] if folder else lib_candidates()
    for d in folders:
        path = os.path.join(d, "svr_save.py")
        if os.path.isfile(path):
            break
    else:
        raise SvrError("svr_save.py wasn't found. Looked in:\n  " + "\n  ".join(folders) +
                       "\n\nPut svr_save.py, svr_tables.py and moves.csv in a 'lib' folder next to the program.")
    spec = importlib.util.spec_from_file_location("svr_save", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["svr_save"] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as e:          # a broken svr_save.py should give a message, not a crash
        sys.modules.pop("svr_save", None)
        raise SvrError(f"svr_save.py in {d} couldn't be loaded:\n{type(e).__name__}: {e}") from e
    ver = getattr(mod, "FORMAT_VERSION", 0)
    if ver < MIN_FORMAT_VERSION:
        raise SvrError(f"svr_save.py in {d} is format v{ver}; this editor needs v{MIN_FORMAT_VERSION} or newer.")
    S, LIB_DIR = mod, d
    return mod


def library_info():
    return {
        "folder": LIB_DIR,
        "format_version": getattr(S, "FORMAT_VERSION", None),
        "tested": getattr(S, "FORMAT_VERSION", None) == TESTED_FORMAT_VERSION,
        "moves_table": bool(getattr(S, "MOVESET", None)),
        "tables_error": getattr(S, "TABLES_ERROR", None),
    }


def load_names(folder=None):
    """moves.csv -> name list (None if missing). folder overrides lib/."""
    for d in ([folder] if folder else []) + [LIB_DIR]:
        if d and os.path.isfile(os.path.join(d, "moves.csv")):
            try:
                return S.load_names(d), d
            except Exception:                 # a damaged csv just means no names
                continue
    return None, None


# ---------------------------------------------------------------------------------------------------
# calling svr_save safely

def call(fn, *args, **kw):
    """run an svr_save function: SystemExit -> SvrError, printed notes -> list. Returns (result, notes)."""
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            res = fn(*args, **kw)
    except SystemExit as e:
        raise SvrError(humanize(str(e.code) if e.code is not None else "unknown error")) from None
    except (KeyError, TypeError, ValueError) as e:
        raise SvrError(f"Unexpected data ({type(e).__name__}: {e}). The file may be damaged or from a "
                       f"different svr_save version.") from e
    lines = [l.strip() for l in (out.getvalue() + err.getvalue()).splitlines() if l.strip()]
    return res, [humanize(l[5:].strip() if l.startswith("note:") else l) for l in lines]


_PATHS = [
    (re.compile(r"story_slots\[(\d)\]\.caw"), lambda m: f"Story save {m.group(1)} superstar"),
    (re.compile(r"story_slots\[(\d)\]"), lambda m: f"Story save {m.group(1)}"),
    # import_json numbers CAW slots 0-2 after flattening; the editor's own messages use 1-3 ('caw_slot N')
    (re.compile(r"caw_slots\[(\d)\]"), lambda m: f"Created Superstar {int(m.group(1)) + 1}"),
    (re.compile(r"caw_slot (\d)"), lambda m: f"Created Superstar {m.group(1)}"),
]


def humanize(msg):
    """svr_save's JSON paths -> words the GUI uses ('caw_slots[0].lower_body.right_foot' -> ...)"""
    for rx, rep in _PATHS:
        msg = rx.sub(rep, msg)
    msg = re.sub(r"\b(upper_body|lower_body|right_\w+|left_\w+|facial_hair|face_paint|multi_card_play|"
                 r"record_table|part1|part2)\b", lambda m: m.group(1).replace("_", " ").replace("part", "part "),
                 msg)
    msg = msg.replace("Add --allow-out-of-range if you want to test it on purpose.", "").replace(
        " Add --allow-out-of-range to write it anyway.", "")
    # path dots (stats.power) -> ' > ', but not sentence ends, numbers or 'svr_save.py'
    msg = re.sub(r"(?<=[A-Za-z0-9\]])\.(?!py\b)(?=[a-z_]+)", " > ", msg)
    return msg.strip()


# ---------------------------------------------------------------------------------------------------
# DeSmuME footer

DSV_TEXT = b"|<--Snip above here to create a raw sav by excluding this DeSmuME savedata footer:"
DSV_COOKIE = b"|-DESMUME SAVE-|"


def default_footer(size=0x2000):
    """the 122-byte footer DeSmuME writes (size, padded size, type, address bytes, memory size, 0).
    Used when a raw .sav is saved as .dsv. Values copied from DeSmuME saves of this game."""
    return DSV_TEXT + struct.pack("<6I", size, size, 2, 2, size, 0) + DSV_COOKIE


# ---------------------------------------------------------------------------------------------------
# the open save

SAVE_SIZE = 0x2000


class SaveDocument:
    def __init__(self, path, raw, foot, names):
        self.path = path
        self.names = names
        self.original = bytes(raw) + bytes(foot)
        self.foot = bytes(foot)
        self.checks = S.check(raw)
        self.model, _ = call(S.export_json, raw, foot, names)
        self.size = len(raw)

    @classmethod
    def open(cls, path, names):
        try:
            with open(path, "rb") as f:
                head = f.read(64)
        except OSError as e:
            raise SvrError(f"Couldn't open the file:\n{e.strerror or e}") from None
        if head[:32] != b"SAVEDATA@WWE2010-SmackDownVSRAW-":
            if len(head) == 0:
                raise SvrError("That file is empty.")
            if head[:32] == b"\xFF" * 32 or head[:32] == b"\0" * 32:
                raise SvrError("That save is blank (never written by the game). Start the game once, let it "
                               "save, then open the new file.")
            raise SvrError("That doesn't look like a WWE SmackDown vs. Raw 2010 (DS) save.\n"
                           "The file should start with SAVEDATA@WWE2010-SmackDownVSRAW-.")
        (raw, foot), _ = call(S.load, path)
        if len(raw) < S.STORY_END:
            raise SvrError(f"That save is only {len(raw)} bytes; SvR 2010 saves are {SAVE_SIZE} bytes. "
                           f"It may be cut short.")
        return cls(path, raw, foot, names)

    @property
    def kind(self):
        return "dsv" if self.foot else "sav"

    @property
    def crc_ok(self):
        return all(ok for _, ok in self.checks)

    def build(self):
        """model -> (save bytes, footer, notes). Raises SvrError on bad values."""
        (raw, foot), notes = call(S.import_json, copy.deepcopy(self.model))
        return bytes(raw), bytes(foot), notes

    def file_bytes(self, fmt):
        raw, foot, notes = self.build()
        if fmt == "dsv":
            return raw + (foot or default_footer(len(raw))), notes, raw, foot
        return raw, notes, raw, foot

    def is_modified(self):
        try:
            data, _, _, _ = self.file_bytes(self.kind)
        except SvrError:
            return True
        return data != self.original

    def write(self, path, fmt):
        """write the save (atomically). Returns the notes. The model is refreshed from what was written."""
        data, notes, raw, foot = self.file_bytes(fmt)
        tmp = path + ".tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        except OSError as e:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise SvrError(f"Couldn't write {os.path.basename(path)}:\n{e.strerror or e}") from None
        self.path = path
        self.original = data
        self.foot = foot if fmt == "dsv" and foot else (default_footer(len(raw)) if fmt == "dsv" else b"")
        self.checks = S.check(bytearray(raw))
        self.model, _ = call(S.export_json, bytearray(raw), self.foot, self.names)
        return notes


# ---------------------------------------------------------------------------------------------------
# option lists for the dropdowns (key, label). Keys are what goes in the model.

BRANDS = [("RAW", "RAW"), ("SD", "SmackDown"), ("ECW", "ECW")]
STAT_KEYS = [("power", "Power"), ("submission", "Submission"), ("speed", "Speed"), ("durability", "Durability")]
DEFAULT_COLOUR = {"tone": 1, "brightness": 33, "brilliance": 33}

MOVE_LABELS = {
    "attack_weak": "Strike (weak)", "attack_strong": "Strike (strong)", "running_attack": "Running attack",
    "fg_weak_B": "Front grapple weak: B", "fg_weak_B+side": "Front grapple weak: B + Left/Right",
    "fg_weak_B+up/down": "Front grapple weak: B + Up/Down", "fg_strong_B": "Front grapple strong: B",
    "fg_strong_B+side": "Front grapple strong: B + Left/Right", "fg_strong_B+up/down": "Front grapple strong: B + Up/Down",
    "bg_weak_B": "Back grapple weak: B", "bg_weak_B+side": "Back grapple weak: B + Left/Right",
    "bg_weak_B+up/down": "Back grapple weak: B + Up/Down", "bg_strong_B": "Back grapple strong: B",
    "bg_strong_B+side": "Back grapple strong: B + Left/Right", "bg_strong_B+up/down": "Back grapple strong: B + Up/Down",
    "downed_attack": "Downed attack", "unknown_always_1": "Slot 16 (unknown, kept as is)",
    "down_upper_faceup": "Ground grapple: upper body, face up", "down_lower_faceup": "Ground grapple: lower body, face up",
    "down_upper_facedown": "Ground grapple: upper body, face down",
    "down_lower_facedown": "Ground grapple: lower body, face down",
    "corner_weak": "Corner grapple (weak)", "corner_strong": "Corner grapple (strong)",
    "diving_standing": "Diving attack: standing opponent", "diving_downed": "Diving attack: downed opponent",
    "taunt": "Taunt", "finisher_inside": "Finisher (in the ring)", "finisher_outside": "Finisher (outside the ring)",
}


def pretty(key):
    return key.replace("_", " ").capitalize()


def extras_number(card):
    """'b93 Face paint 55 and 56' (card picture index) -> 29 (its number in Cards > Extras)"""
    m = re.match(r"b(\d+)", card or "")
    if not m:
        return None
    b = int(m.group(1))
    return (b if b < 25 else b + 20 if b < 90 else b - 65) + 1


def lock_suffix(card):
    n = extras_number(card)
    return f"   [needs Extras {n}]" if n else ""


class Options:
    def __init__(self, names):
        self.names = names
        self._moves = {}

    # --- profile
    def wrestler_items(self):
        out = []
        for i in range(31):
            nm = self.names[S.ENTRANCE_NAMES_AT + i].strip() if self.names and len(self.names) > S.ENTRANCE_NAMES_AT + i \
                else ("Original" if i == 30 else f"Wrestler {i}")
            out.append((i, f"{i:02d}  {nm}"))
        return out

    # --- head
    def head_items(self, field):
        _, has_none, ids = S.HEAD_MENUS[field]
        names = S.HEAD_NAMES[field]
        locks = S.HEAD_UNLOCKS.get(field, {})
        out = []
        for i, nm in enumerate(names):
            menu = i if has_none else i + 1
            out.append((menu, nm + lock_suffix(locks.get(menu))))
        return out

    # --- attire
    def base_items(self, t):
        return [(i, e[1] + ("   (hides this area's parts)" if e[3] else "")) for i, e in enumerate(S.upper_choices(t))]

    def garment_items(self):
        return [(g, nm + (lock_suffix("b104") if g == 8 else "")) for g, nm in enumerate(S.GARMENTS)]

    def garment_pattern_items(self, g):
        if g == 0:
            return []
        return [(i + 1, e[1].split(": ", 1)[-1] + ("   (hides the top's parts)" if e[3] else ""))
                for i, e in enumerate(S.garment_patterns(g))]

    def part_entries(self, t):
        """[(menu, label, kind)] kind = 'paint' / 'item' / None for the None entry"""
        out = []
        for i, e in enumerate(S.upper_choices(t)):
            kind = None if i == 0 else ("paint" if S._folder(e[0]) in S.PAINT_FOLDERS else "item")
            out.append((i, e[1] + lock_suffix(e[2]), kind))
        return out

    def is_metallic(self, t, pattern):
        ch = S.upper_choices(t)
        return isinstance(pattern, int) and 0 < pattern < len(ch) and bool(ch[pattern][3])

    def top_metallic(self, garment, pattern):
        if not isinstance(garment, int) or not isinstance(pattern, int) or garment < 1:
            return False
        pats = S.garment_patterns(garment)
        return 0 < pattern <= len(pats) and bool(pats[pattern - 1][3])

    # --- costumes
    def costume_base_items(self, key):
        return [(0, "None")] + [(i + 1, b[0]) for i, b in enumerate(S.COSTUME_MENUS[key][1])]

    def costume_pattern_items(self, key, base):
        if not base:
            return []
        items = S.COSTUME_MENUS[key][1][base - 1][1]
        return [(i + 1, nm + lock_suffix(card)) for i, (_, nm, card) in enumerate(items)]

    def animal_items(self):
        return [(i, nm + lock_suffix(card)) for i, (_, nm, card) in enumerate(S.ANIMAL_COSTUME[1])]

    # --- moves
    def move_items(self, cat):
        """cat = category code, or None for finishers (every category). Keys are 'FG362' codes."""
        if cat in self._moves:
            return self._moves[cat]
        cats = list(S.MOVE_CATS.items()) if cat is None else [(cat, S.MOVE_CATS[cat])]
        out = []
        for code, (pre, first, count, what) in cats:
            for n in range(1, count + 1):
                nm = self.names[first + n - 1].strip() if self.names and first + n - 1 < len(self.names) else ""
                label = f"{pre}{n}  {nm}" if nm else f"{pre}{n}"
                out.append((f"{pre}{n}", label + (f"   ({what})" if cat is None else "")))
        self._moves[cat] = out
        return out


def move_code(value):
    """model move value ('FG362 Batista Bomb', 'FG362', 1) -> its key"""
    if isinstance(value, int):
        return value
    return str(value).strip().split(" ")[0]


# ---------------------------------------------------------------------------------------------------
# Story helpers

def story_bytes(slot):
    """the raw Story progress record of a story slot dict (bytes), or None"""
    rw = slot.get("raw") or {}
    if not rw.get("progress_bytes"):
        return None
    try:
        return S.unblob(rw["progress_bytes"], "progress_bytes")
    except SystemExit:
        return None


def story_info(slot):
    """read-only Story values the GUI shows (from the raw record, which v10 keeps as is)"""
    p = story_bytes(slot)
    ro = (slot.get("progress") or {}).get("read_only", {})
    info = dict(ro)
    if p and len(p) >= S.STORY_SIZE:
        info["week"] = p[S.S_WEEK]
        info["day_index"] = p[S.S_DAY]
        info["other_health"] = list(p[S.S_HEALTH + 1:S.S_HEALTH + 5])
        info["training_points"] = dict(zip(S.TRAIN_STATS, struct.unpack_from("<4H", p, S.S_TRAIN)))
        info["time_seconds"] = struct.unpack_from("<I", p, S.S_TIME)[0]
        ranks = {}
        for k, (g, _) in enumerate(S.GYMS):
            v = struct.unpack_from("<6H", p, S.S_RANK + 12 * k)
            ranks[g] = ([None if x == S.RANK_EMPTY else x for x in v[:3]],
                        [None if x == S.RANK_EMPTY else x for x in v[3:]])
        info["gym_rankings"] = ranks
    return info


def health_full(durability):
    return (100 + 10 * int(durability)) & 0xFF


def condition(main_health, other_health, durability):
    """(icon number, text) for a live preview"""
    icon = S.story_condition([main_health] + list(other_health or [main_health] * 4), int(durability))
    return icon, S.CONDITION_ICONS[icon]


# ---------------------------------------------------------------------------------------------------
# summary for the Main page

def summary(model):
    out = {"caws": [], "stories": [], "cards": {}, "match_counts": []}
    for s in model["caw_slots"]:
        out["caws"].append((s["slot"], s.get("name") if s.get("in_use") else None))
    cards = model["progress"]["cards"]
    for cat, entries in cards.items():
        got = sum(1 for c in entries.values() if c.get("obtained") or c.get("count", 0) > 0)
        out["cards"][cat] = (got, len(entries))
    out["match_counts"] = [(k, c.get("count", 0)) for k, c in cards["match"].items()]
    for s in model["story_slots"]:
        if not s.get("in_use"):
            out["stories"].append({"slot": s["slot"], "in_use": False})
            continue
        p = s["progress"]
        info = story_info(s)
        dur = (p.get("stats") or {}).get("durability", 0)
        out["stories"].append({
            "slot": s["slot"], "in_use": True, "name": s["caw"].get("name", ""), "money": p["money"],
            "health": p["health"], "health_full": health_full(dur),
            "condition": condition(p["health"], info.get("other_health"), dur)[1],
            "week": info.get("week"), "chapter": info.get("chapter"), "show": info.get("show"),
            "day": info.get("day"), "time_played": info.get("time_played"),
        })
    return out


# ---------------------------------------------------------------------------------------------------
# CAW import / export (.json like svr_save --export-caw, .cas = the raw 0x180-byte record)

CAS_EXT = ".cas"


def caw_record(caw, where="caw"):
    """a CAW dict (with 'stats') -> the 0x180-byte record svr_save would write"""
    caw = {k: v for k, v in caw.items() if k not in ("slot", "in_use")}
    rec, notes = call(S.caw_from_json, copy.deepcopy(caw), S.FORMAT_VERSION, where)
    return bytes(rec), notes


def export_caw(caw, path, names):
    rec, notes = caw_record(caw)
    if path.lower().endswith(CAS_EXT):
        data = rec
        mode = "wb"
    else:
        mini = {"format": S.CAW_FORMAT, "format_version": S.FORMAT_VERSION, "help": S.CAW_HELP,
                "caw": S.caw_to_json(rec, names)}
        buf = io.StringIO()
        S.dump_json(mini, buf)
        data = buf.getvalue()
        mode = "w"
    try:
        with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
            f.write(data)
    except OSError as e:
        raise SvrError(f"Couldn't write {os.path.basename(path)}:\n{e.strerror or e}") from None
    return notes


def check_cas(rec):
    """sanity checks on a raw CAW record before it goes into a save"""
    if len(rec) != S.SLOT_SIZE:
        raise SvrError(f"A .cas file is exactly {S.SLOT_SIZE} bytes (one CAW record); this one is {len(rec)}.")
    problems = []
    if rec[S.F_USED] != 1:
        problems.append("the 'in use' byte isn't 1 (empty record?)")
    if rec[S.F_BRAND] > 2:
        problems.append(f"brand {rec[S.F_BRAND]} (0-2)")
    for name, off in (("Power", S.F_POWER), ("Submission", S.F_SUB), ("Speed", S.F_SPEED), ("Durability", S.F_DUR)):
        if rec[off] > 10:
            problems.append(f"{name} {rec[off]} (0-10)")
    if rec[S.F_HEIGHT] > 7:
        problems.append(f"height {rec[S.F_HEIGHT] + 1} (1-8)")
    if rec[S.F_BODY] > 4:
        problems.append(f"body type {rec[S.F_BODY] + 1} (1-5)")
    for name, off in (("entrance", S.F_ENTRANCE), ("music", S.F_MUSIC)):
        if rec[off] > 30:
            problems.append(f"{name} {rec[off]} (0-30)")
    if problems:
        raise SvrError("That .cas file doesn't look like a valid CAW record:\n  - " + "\n  - ".join(problems))


def read_caw_file(path, names):
    """.json (svr_save CAW file) or .cas -> (CAW dict with stats, notes)"""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise SvrError(f"Couldn't open the file:\n{e.strerror or e}") from None
    if path.lower().endswith(".json") or data[:1] in (b"{", b"\xef"):
        try:
            mini = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as e:
            raise SvrError(f"That JSON file can't be read: {e}") from None
        if not isinstance(mini, dict) or mini.get("format") != S.CAW_FORMAT:
            if isinstance(mini, dict) and mini.get("format") == "svr2010-save":
                raise SvrError("That's a whole-save JSON, not a CAW file. Export a single CAW with this editor "
                               "(or svr_save.py --export-caw) and import that.")
            raise SvrError("That JSON isn't a CAW file from this editor or svr_save.py --export-caw.")
        ver = mini.get("format_version")
        if ver not in S.CAW_COMPATIBLE:
            raise SvrError(f"That CAW file is format v{ver}; this version reads "
                           f"{', '.join(map(str, S.CAW_COMPATIBLE))}. Export it again with the latest version.")
        rec, notes = call(S.caw_from_json, mini["caw"], ver, "caw")
    else:
        rec, notes = bytearray(data), []
        check_cas(rec)
    caw = S.caw_to_json(bytes(rec), names)
    # it has to survive the trip back too (catches records svr_save can't represent)
    caw_record(caw)
    return caw, notes
