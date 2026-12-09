#!/usr/bin/env python3
"""
svr_tables.py - read the roster / arena / music / entrance / card tables out of
WWE SmackDown vs. Raw 2010 (NDS, CXUE) code files and dump them to CSV.

Point it at the folder Tinke/ndstool extracted, the one with:
    arm9.bin  y9.bin  overlay9_0 ... overlay9_16

It decompresses everything in memory (the game BLZ-compresses all of it,
which is why the hex looks like garbage), then reads the tables.

    python svr_tables.py dump  <folder> [-o out_folder]
    python svr_tables.py unpack <folder> [-o out_folder]
    python svr_tables.py files  <folder> [-o out_folder]
    python svr_tables.py msg    <folder> [-o out_folder]

'dump'   writes CSVs: roster.csv, npcs.csv, arenas.csv, music.csv,
         entrances.csv, cards.csv (with save offsets), season_talk.csv, moves.csv,
         story_weeks.csv (week -> chapter / show, needs season/msg_subtitle.msg),
         caw_part_types.csv, caw_parts.csv (Create-A-Superstar menus)
         (put msg_motion.msg anywhere in the folder to get move names)
'msg'    finds every .msg under the folder (packed or not) and writes
         msg_text.csv: one row per string, all 8 language slots side by side
'files'  reads fnt.bin + fat.bin and writes rom_file_list.csv
         (every file in the ROM with its size and offset)
'unpack' writes decompressed copies of arm9 + overlays, plus a y9.bin with
         the "compressed" flags cleared, so you can hex-edit and rebuild.
         UNTESTED in an emulator yet - see the notes at the bottom.

Needs blz.py in the same folder for dump / unpack (it unpacks arm9 and the overlays).
svr_save.py imports this file for the move tables only, and that works without blz.py.
Read-only on your input folder; never touches the ROM.

All addresses are for the US version (game code CXUE). Other regions will
have everything shifted, so don't trust these numbers there.
"""
import argparse
import csv
import os
import re
import struct
import sys

# blz.py sits next to this script - make sure Python can find it
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def blz_decompress(data):
    """arm9 / overlay unpacking, only needed for 'dump'. Imported here so svr_save.py can use the
    move tables without blz.py in the folder."""
    try:
        from blz import blz_decompress as dec
    except ImportError:
        sys.exit("svr_tables.py dump needs blz.py in the same folder (it unpacks arm9.bin and the overlays)")
    return dec(data)

ARM9_BASE = 0x02000000

# --- where stuff lives (RAM addresses, US version) ---------------------------
ROSTER = 0x020983E8        # 30 superstars x 76 bytes
ROSTER_COUNT = 30
ALPHA_ORDER = 0x0209BCFC   # 30 x u32 roster IDs, A-Z by name (card order)
NPCS = 0x0207493C          # character IDs 39-48, same 76-byte layout
NPC_COUNT = 10
REC = 76
ARENAS = 0x02099580        # 15 x (display name ptr, short code ptr)
ARENA_COUNT = 15
MUSIC_REMAP = 0x02099540   # u16 per character ID 0..30 -> BGM_entrance_NN
MUSIC_A = 0x020995F8       # u32 per track 0..30 (meaning unconfirmed)
MUSIC_B = 0x02099674       # u32 per track 0..30 (meaning unconfirmed)
MODULE_PARAMS_OFF = 0xB9C  # file offset of the SDK module params in arm9.bin

# overlay 15 (entrances)
ENT_MAIN = 0x021118A4      # 31 x 20 bytes
ENT_CAM2 = 0x02111B38      # 31 x (ptr, count)
ENT_LIGHT2 = 0x02119D18    # 31 x (ptr, count)
ENT_EVT1 = 0x0211C8C8      # 31 x (ptr, count)
ENT_EVT2 = 0x0211C9C0      # 31 x (ptr, count)

# overlay 3 (card gallery)
CARD_SHEETS = 0x020C31FC   # 14 NCGR path ptrs, then 14 NCER path ptrs
CARD_TABLES = {"a": (0x020C318C, 18), "b": (0x020C32A8, 110), "c": (0x020C326C, 30)}
CARD_SHEET_NAMES = ["b00_09", "b10_19", "b20_29", "b30_44", "b45_59", "b60_74",
                    "b75_89", "b90_99", "b100_109", "a00_09", "a10_19",
                    "c00_09", "c10_19", "c20_29"]

# Create-A-Superstar part menus (all in arm9). Both are ARM "switch on part type"
# functions with one case per CAW part field (58 of them, save slot +0x0C + 4*type):
#   PART_LIST_SWITCH  case N -> pointer to that part's menu list (8-byte records)
#   PART_COUNT_SWITCH case N -> number of entries in that list
PART_LIST_SWITCH = 0x02052930
PART_COUNT_SWITCH = 0x02052C2C
PART_TYPES = 58
# the head parts we've matched to the in-game menus (type: name, texture folder)
HEAD_PARTS = {
    46: ("face", "h/01/h01_{:02d}"), 47: ("eyebrows", "h/02/h02_{:02d}"),
    48: ("mouth", "h/04/h04_{:02d}"), 49: ("facial_hair", "h/05/h05_{:02d}"),
    50: ("mask", "s/02/s02_{:02d}"), 51: ("face_paint", "s/01/s01_{:02d}"),
    52: ("eyes", "h/03/h03_{:02d}"), 53: ("hair", "a/a{:02d}"),
    56: ("accessory", "e/e{:02d}"),
}
# other part types we can name (texture paths not worked out yet)
OTHER_PARTS = {54: "upper_clothing", 55: "lower_clothing", 57: "animal_costume"}
# the 17 base body fields that the Body Type menu rewrites (b/01 textures, item = body type below)
BODY_BASE_TYPES = [0, 3, 5, 7, 10, 13, 16, 19, 21, 26, 28, 30, 33, 36, 39, 42, 44]
BODY_TYPE_ITEM = {1: 4, 2: 1, 3: 2, 4: 3, 5: 5}   # type 3 is inferred, the rest seen in saves

# where each menu's names sit in msg_cas.msg, as (first, last) line ranges.
# Names go by menu position (Face 08 is the 8th face in the menu, whatever file it uses).
# A list that starts with None uses the None line too. Face/eyebrows have a few spare names.
CAS_NAMES = {
    53: [(12, 44)], 46: [(45, 59)], 47: [(60, 80)], 52: [(81, 93)], 48: [(94, 102)],
    49: [(103, 134)], 51: [(135, 196)], 50: [(197, 221)], 56: [(222, 271)],
    54: [(279, 286), (288, 296), (298, 306)],                  # short sleeve, long sleeve 1, 2
    55: [(308, 322), (324, 338), (340, 353), (355, 368)],      # shorts, short pants, long pants 1, 2
    57: [(274, 277)],                                          # None, Bear, Panda, Tiger
}
# Upper body areas (attire menu). Part type -> (area, slot). Names in msg_cas go by group:
# a group = all records of one folder (folders 3/4 split again at item 50: paint < 50 <= logos),
# named by position inside the group.
UPPER_AREAS = {
    0: ("top", "base"), 1: ("top", "part1"), 2: ("top", "part2"),
    3: ("right_shoulder", "base"), 4: ("right_shoulder", "part1"),
    5: ("left_shoulder", "base"), 6: ("left_shoulder", "part1"),
    7: ("right_elbow", "base"), 8: ("right_elbow", "part1"), 9: ("right_elbow", "part2"),
    10: ("left_elbow", "base"), 11: ("left_elbow", "part1"), 12: ("left_elbow", "part2"),
    13: ("right_wrist", "base"), 14: ("right_wrist", "part1"), 15: ("right_wrist", "part2"),
    16: ("left_wrist", "base"), 17: ("left_wrist", "part1"), 18: ("left_wrist", "part2"),
    19: ("right_hand", "base"), 20: ("right_hand", "part1"),
    21: ("left_hand", "base"), 22: ("left_hand", "part1"),
}
# Lower body areas (types 23-45, same Costume screen below Full Pants). Confirmed with 3 saves
# (Johnson / Ryback / The Fiend, 2026-12-03): every field matched the menu names the user read off.
LOWER_AREAS = {
    23: ("trunks", "base"), 24: ("trunks", "part1"), 25: ("trunks", "part2"),
    26: ("right_thigh", "base"), 27: ("right_thigh", "part1"),
    28: ("left_thigh", "base"), 29: ("left_thigh", "part1"),
    30: ("right_knee", "base"), 31: ("right_knee", "part1"), 32: ("right_knee", "part2"),
    33: ("left_knee", "base"), 34: ("left_knee", "part1"), 35: ("left_knee", "part2"),
    36: ("right_ankle", "base"), 37: ("right_ankle", "part1"), 38: ("right_ankle", "part2"),
    39: ("left_ankle", "base"), 40: ("left_ankle", "part1"), 41: ("left_ankle", "part2"),
    42: ("right_foot", "base"), 43: ("right_foot", "part1"),
    44: ("left_foot", "base"), 45: ("left_foot", "part1"),
}
ATTIRE_AREAS = {**UPPER_AREAS, **LOWER_AREAS}
# Part 1 / Part 2 pairing (ov6 0x020CA8D0, the menu filter): when the other slot holds body paint /
# logo (folder 3 or 4) this slot only offers the area's own items (accessory, pad, belt, boots...);
# when the other slot holds one of those items (folder 5+) this slot only offers paint / logos;
# when the other slot is None everything is offered. So an area holds at most one paint and one item.
PART_PAIRS = {1: 2, 2: 1, 8: 9, 9: 8, 11: 12, 12: 11, 14: 15, 15: 14, 17: 18, 18: 17,
              24: 25, 25: 24, 31: 32, 32: 31, 34: 35, 35: 34, 37: 38, 38: 37, 40: 41, 41: 40}
PAINT_FOLDERS = (3, 4)
CAS_PATTERNS = 370       # Plain, Stripes 01 ... Mesh (25, by item number 1-25)
CAS_GARMENTS = 490       # Full Body, T-Shirt, Baby T, Shirt, Tank Top, Singlet, Vest, One-Shoulder Singlet
CAS_GROUP_START = {      # (folder, logo?) -> first msg_cas line, for the upper part lists
    ("top", 5, False): 499,          # Accessory 01-16
    ("top", 3, False): 416,          # Front Body Paint
    ("top", 3, True): 455,           # Front Body Logo
    ("top", 4, False): 436,          # Back Body Paint
    ("top", 4, True): 472,           # Back Body Logo
    ("limb", 3, False): 396,         # Body Paint
    ("limb", 6, False): 516,         # Elbow pad
    ("limb", 7, False): 528,         # Wristband
    ("limb", 8, False): 546,         # Gloves
    ("trunks", 9, False): 560,       # Belt 01-14
    ("trunks", 3, False): 416,       # Front Body Paint (prefix not checked in game yet; numbering is)
    ("trunks", 4, False): 436,       # Back Body Paint
    ("trunks", 4, True): 472,        # Back Body Logo (Johnson: item 62 = Back Body Logo 13, matches)
    ("leg", 3, False): 396,          # Body Paint
    ("leg", 10, False): 575,         # Knee Pad 01-06
    ("leg", 11, False): 582,         # Boots 01-08 (ankle, first boots list)
    ("foot", 11, False): 595,        # Boots 01-12 (foot, second boots list)
}


def area_kind(n):
    """which name group a part list uses"""
    area = ATTIRE_AREAS[n][0]
    if area == "top":
        return "top"
    if area == "trunks":
        return "trunks"
    if n in UPPER_AREAS:
        return "limb"
    return "foot" if area.endswith("_foot") else "leg"


def pattern_item_names(cas, recs_folder2):
    """item number -> pattern name, from the folder-2 (pattern) list order"""
    # names follow the item number, not the menu position: the flag-0x40 record (item 23) is
    # Metallic, the pattern the user saw remove the parts (2026-11-30)
    return {item: cas[CAS_PATTERNS + item - 1].strip() for item in recs_folder2}


def upper_names(n, recs, cas, pattern_names):
    """menu names for one attire part list (upper 0-22, lower 23-45) and the base types; '' where unknown"""
    out = []
    if n == 0 or n in BODY_BASE_TYPES or n == 23:
        for r in recs:
            if r[0] == 1:
                out.append("None")
            elif n == 0 and r[0] >= 3:
                out.append(f"{cas[CAS_GARMENTS + r[0] - 2].strip()}: {pattern_names.get(r[1], '?')}")
            elif r[0] == 2:
                pre = f"{cas[CAS_GARMENTS].strip()}: " if n == 0 else ""
                out.append(pre + pattern_names.get(r[1], "?"))
            else:
                out.append("")
        return out
    if n not in ATTIRE_AREAS:
        return [""] * len(recs)
    kind = area_kind(n)
    pos = {}
    for i, r in enumerate(recs):
        if i == 0 and r[1] == 0:                              # first record, item 0 = None
            out.append("None")
            pos["none"] = 1
            continue
        key = (kind, r[0], r[1] > 50)
        pos[key] = pos.get(key, 0) + 1
        start = CAS_GROUP_START.get(key)
        out.append(cas[start + pos[key] - 1].strip() if start else "")
    return out

# unlock byte in a menu record = the card's index in the save (= its place in the Extras list, 0-based);
# 0xFF = available from the start. The save / menu order is arenas 0-24, CAW items 25-44, finishers 45-109,
# while the card picture table (cards.csv 'index') has finishers first, so for CAW items b = unlock + 65.
UNLOCK_CARD_OFFSET = 65


def extras_save_index(b):
    """card picture table index (cards.csv 'b' index) -> save / Extras menu index (0-based)"""
    return b if b < 25 else b + 20 if b < 90 else b - 65


def extras_art_index(s):
    """save / Extras menu index (0-based) -> card picture table index"""
    return s if s < 25 else s + 65 if s < 45 else s - 20


# where each card category lives in the save (0x080 block): count array, obtained bits, NEW bits
CARD_SAVE = {"a": ("match", 0x118, 0x12C, 0x130), "b": ("extras", 0x088, 0x0F8, 0x108),
             "c": ("profile", 0x134, 0x154, 0x158)}

# overlay 5 (season / story)
SEASON_TALK = 0x020D73A8   # 37 x path ptr ("Talk/Batista/" ...)


class Mem:
    """arm9 + whatever overlays you load, addressed by RAM address"""

    def __init__(self):
        self.segs = []

    def add(self, base, data, name):
        self.segs.append((base, data, name))

    def _find(self, addr):
        for base, data, name in self.segs:
            if base <= addr < base + len(data):
                return base, data
        raise KeyError(f"address {addr:08X} isn't in any loaded file")

    def read(self, addr, n):
        base, data = self._find(addr)
        return data[addr - base: addr - base + n]

    def u32(self, addr):
        return struct.unpack("<I", self.read(addr, 4))[0]

    def cstr(self, addr):
        base, data = self._find(addr)
        o = addr - base
        return data[o:data.index(b"\0", o)].decode("latin-1")


def load(folder, wanted_overlays):
    y9 = open(os.path.join(folder, "y9.bin"), "rb").read()
    arm9 = blz_decompress(open(os.path.join(folder, "arm9.bin"), "rb").read())
    mem_by_ov = {}
    for ov in wanted_overlays:
        _, ram, size = struct.unpack_from("<3I", y9, ov * 32)
        raw = open(os.path.join(folder, f"overlay9_{ov}"), "rb").read()
        dec = blz_decompress(raw)
        if len(dec) != size:
            # if this fires, it's probably a different region / version
            sys.exit(f"overlay9_{ov}: decompressed to {len(dec):#x}, y9 says {size:#x}")
        m = Mem()
        m.add(ARM9_BASE, arm9, "arm9")
        m.add(ram, dec, f"ov{ov}")
        mem_by_ov[ov] = m
    base = Mem()
    base.add(ARM9_BASE, arm9, "arm9")
    return base, mem_by_ov


def lz10(d):
    """plain old LZ10 - the .msg files in the ROM are packed with this"""
    size = d[1] | d[2] << 8 | d[3] << 16
    p = 4
    if size == 0:  # big-file variant, real size is in the next word
        size = struct.unpack_from("<I", d, 4)[0]
        p = 8
    out = bytearray()
    while len(out) < size:
        flags = d[p]
        p += 1
        for b in range(8):
            if len(out) >= size:
                break
            if flags & (0x80 >> b):
                x = d[p] << 8 | d[p + 1]
                p += 2
                n, disp = (x >> 12) + 3, (x & 0xFFF) + 1
                for _ in range(n):  # byte-by-byte on purpose, copies can overlap
                    out.append(out[-disp])
            else:
                out.append(d[p])
                p += 1
    return bytes(out)


def read_msg(path):
    """returns a list of records, each one a list of 8 strings (one per language slot)"""
    d = open(path, "rb").read()
    if d[4:8] != b"TEXT":  # still compressed (that's how they sit in the ROM)
        d = lz10(d)
    per = d[8]
    nrec = d[9] | d[10] << 8 | d[11] << 16
    offs = struct.unpack_from(f"<{per * nrec}I", d, 16)
    recs = []
    for r in range(nrec):
        row = []
        for s in range(per):
            o = offs[r * per + s]
            row.append(d[o:d.index(b"\0", o)].decode("utf-8", "replace"))
        recs.append(row)
    return recs


def find_msg_motion(folder):
    """msg_motion.msg is optional - if it's lying around we use it to name taunts/entrances"""
    for root, _, names in os.walk(folder):
        if "msg_motion.msg" in names:
            return [r[1] for r in read_msg(os.path.join(root, "msg_motion.msg"))]
    return None


# ---------------------------------------------------------------------------
# Moves. Every move is "category + number". The number is the animation file
# number (FG362 -> /3D/Character/ica/05_FG/FG362_0.abca etc.), and the name is
# msg_motion[first_name + number - 1]. Category codes = animation folder number - 1.
# Checked against all 27 default CAW moves, 4 finisher changes, 2 taunt changes,
# and every superstar's finisher (Batista Bomb, Spear, Swanton, Air Bourne...).
MOVE_CATS = {
    # code: (prefix, first msg_motion index, how many have names, what it is)
    1: ("SA", 9, 27, "Strike attack"),
    2: ("RA", 36, 8, "Running attack"),
    3: ("DA", 44, 5, "Downed attack"),
    4: ("FG", 49, 378, "Front grapple"),
    5: ("BG", 427, 88, "Back grapple"),
    6: ("AH", 515, 62, "Down grapple, upper body, face up"),
    7: ("AL", 577, 29, "Down grapple, lower body, face up"),
    8: ("BH", 606, 9, "Down grapple, upper body, face down"),
    9: ("BL", 615, 13, "Down grapple, lower body, face down"),
    10: ("CG", 628, 68, "Corner grapple"),
    11: ("DS", 696, 16, "Diving attack, standing opponent"),
    12: ("DD", 712, 17, "Diving attack, downed opponent"),
    13: ("TA", 729, 70, "Taunt"),
}
ENTRANCE_NAMES_AT = 799   # msg_motion[799 + roster ID]; 829 = "Original" (ID 30)

# the 28 u16s of a moveset (roster +0x0E, CAW slot +0xF8): (label, category code)
# category None = the whole value is a finisher code: (number << 4) | category
MOVESET = [
    ("attack_weak", 1), ("attack_strong", 1), ("running_attack", 2),
    ("fg_weak_B", 4), ("fg_weak_B+side", 4), ("fg_weak_B+up/down", 4),
    ("fg_strong_B", 4), ("fg_strong_B+side", 4), ("fg_strong_B+up/down", 4),
    ("bg_weak_B", 5), ("bg_weak_B+side", 5), ("bg_weak_B+up/down", 5),
    ("bg_strong_B", 5), ("bg_strong_B+side", 5), ("bg_strong_B+up/down", 5),
    ("downed_attack", 3), ("unknown_always_1", 0),
    ("down_upper_faceup", 6), ("down_lower_faceup", 7),
    ("down_upper_facedown", 8), ("down_lower_facedown", 9),
    ("corner_weak", 10), ("corner_strong", 10),
    ("diving_standing", 11), ("diving_downed", 12),
    ("taunt", 13), ("finisher_inside", None), ("finisher_outside", None),
]


def move_name(names, cat, num):
    """'FG362 Batista Bomb' style label (or just 'FG362' if we have no text)"""
    if cat not in MOVE_CATS:
        return f"cat{cat}#{num}"
    pre, first, count, _ = MOVE_CATS[cat]
    label = f"{pre}{num}"
    if names and 1 <= num <= count:
        label += " " + names[first + num - 1].strip()
    return label


def decode_moveset(u16s, names=None):
    """28 numbers -> {label: 'FG362 Batista Bomb', ...}"""
    out = {}
    for (label, cat), v in zip(MOVESET, u16s):
        if cat is None:                       # finisher: low 4 bits = category
            out[label] = move_name(names, v & 15, v >> 4)
        elif cat == 0:
            out[label] = v
        else:
            out[label] = move_name(names, cat, v)
    return out


def move_db(names):
    """every nameable move, with the number you'd write for it"""
    rows = []
    for cat, (pre, first, count, what) in MOVE_CATS.items():
        for n in range(1, count + 1):
            rows.append({"category": pre, "category_code": cat, "what": what, "number": n,
                         "write_as_u16": f"{n:04X}",
                         # only grapples etc. have been seen as finishers, but the
                         # format allows any category
                         "finisher_code": f"{(n << 4) | cat:04X}",
                         "msg_motion_index": first + n - 1,
                         "name": names[first + n - 1].strip() if names else "",
                         "anim_file": f"{pre}{n}"})
    for eid in range(31):
        rows.append({"category": "EN", "category_code": "", "what": "Entrance / music",
                     "number": eid, "write_as_u16": f"{eid:02X} (byte)", "finisher_code": "",
                     "msg_motion_index": ENTRANCE_NAMES_AT + eid,
                     "name": names[ENTRANCE_NAMES_AT + eid].strip() if names else "",
                     "anim_file": ""})
    return rows


def find_msg_motion(folder):
    """msg_motion.msg is optional - if it's lying around we use it to name moves/entrances"""
    for root, _, names in os.walk(folder):
        if "msg_motion.msg" in names:
            return [r[1] for r in read_msg(os.path.join(root, "msg_motion.msg"))]
    return None


def char_rows(m, table, count, first_id, motion_names=None):
    rows = []
    for i in range(count):
        a = table + i * REC
        d = m.read(a, REC)
        disp, short = struct.unpack_from("<II", d, 0)
        brand, scale = struct.unpack_from("<Hxxh", d, 8)
        block = d[0x0E:0x46]                 # 56 bytes, same shape as a CAW's block
        attrs = list(d[0x46:0x4A])           # 4 bytes, matches CAW attribute bytes
        u16s = struct.unpack("<28H", block)
        extra = decode_moveset(u16s, motion_names)
        eid = first_id + i
        if motion_names:
            # entrance names sit at 799.. in roster order; NPCs don't have one
            extra["entrance_name"] = motion_names[ENTRANCE_NAMES_AT + eid] if eid < 30 else "(none)"
        rows.append({
            "id": first_id + i,
            "ram_addr": f"{a:08X}",
            "arm9_file_offset": f"{a - ARM9_BASE:X}",
            "display_name": m.cstr(disp),
            "short_name": m.cstr(short),
            # body + head, each as .nsbmd (model) and .nsbtx (textures)
            "model_files": f"/3D/Character/imd/{m.cstr(short)}_B / _H (.nsbmd + .nsbtx)",
            "brand?(0RAW 1SD 2ECW)": brand,
            "scale?(4096=1.0)": scale,
            "scale_as_float": round(scale / 4096, 3),
            "attr_bytes(+46..49)": " ".join(map(str, attrs)),
            # byte order proven with one-change CAW saves: Power, Submission, Speed, Durability (0-10)
            "power": attrs[0], "submission": attrs[1], "speed": attrs[2], "durability": attrs[3],
            "block_u16(+0E..45)": " ".join(f"{x:04X}" for x in u16s),
            **extra,
        })
    return rows


def write_csv(path, rows):
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"  wrote {path} ({len(rows)} rows)")


def find_file(folder, name):
    """first file with this name anywhere under the folder (msg_name lives in season/)"""
    for root, _, names in os.walk(folder):
        if name in names:
            return os.path.join(root, name)
    return None


# where each category's text lives. Same index math for msg_card and msg_name:
#   msg_card: 0 = error line, then a (18), b (110), c (30)
#   msg_name: a = 37..56 (20 slots, 2 blank), b = 57..166, c = 167..196 (A-Z order)
CARD_TEXT_AT = {"a": (1, 37), "b": (19, 57), "c": (129, 167)}


def clean_card_name(raw):
    """'"Night of Champions"\u3000Card' -> Night of Champions"""
    t = re.sub(r'[\s\u3000"]*Card$', "", raw.strip())
    return t.strip().strip('"').strip()


def card_text(cat, i, cmsg, nmsg, roster, az_order, b_by_name):
    """name + description for one card. Also works out whose card a 'c' card is."""
    mc, mn = CARD_TEXT_AT[cat]
    desc = cmsg[mc + i].strip() if mc + i < len(cmsg) else ""
    raw = nmsg[mn + i].strip() if mn + i < len(nmsg) else ""
    name = clean_card_name(raw)
    if cat == "a":
        # the description's first line is the proper title ("Tadpole Splash"); msg_name has "Tadpole splash"
        name = desc.split("\n")[0].strip() or name
    if cat == "b":
        # msg_card and msg_name list arena/finisher/item cards in different orders,
        # so match by the quoted name in the description instead of by position
        # the quoted name in the description is the card's real name. msg_name's own
        # copy of it is only used for name_raw, and it doesn't always exist there.
        q = re.search(r'"([^"]+)"', desc)
        if q:
            name = q.group(1).strip()
            raw = b_by_name.get(name, raw)
    out = {
        "name": name,
        "name_raw": raw,
        "description": desc.replace("\n", " | "),
        "wrestler_roster_id": "",       # only category c cards are a wrestler
        "wrestler": "",
    }
    if cat == "c" and i < len(az_order):
        rid = az_order[i]
        out["wrestler_roster_id"] = rid
        out["wrestler"] = roster[rid]["display_name"] if rid < len(roster) else ""
    return out


# ---------------------------------------------------------------------------
# CAW part menus

def _arm_branch(m, addr):
    """where a 'b xxx' instruction at addr jumps to"""
    w = m.u32(addr)
    off = w & 0xFFFFFF
    if off & 0x800000:
        off -= 0x1000000
    return addr + 8 + off * 4


def _arm_mov_imm(m, addr):
    """the number in a 'mov r0, #imm' (ARM rotated immediate)"""
    w = m.u32(addr)
    if (w & 0x0FFFF000) != 0x03A00000:
        raise ValueError(f"{addr:08X} isn't a mov r0,#imm")
    imm, rot = w & 0xFF, ((w >> 8) & 0xF) * 2
    return ((imm >> rot) | (imm << (32 - rot))) & 0xFFFFFFFF


def caw_part_lists(m):
    """[(type, list address, count)] straight out of the two switch functions.
    Case 0 of 'addls pc, pc, r0, lsl #2' sits 8 bytes after the addls itself."""
    out = []
    for n in range(PART_TYPES):
        case = _arm_branch(m, PART_LIST_SWITCH + 0x0C + 4 * n)    # -> ldr r0,[pc,#x]
        w = m.u32(case)
        lst = m.u32(case + 8 + (w & 0xFFF))
        count = _arm_mov_imm(m, _arm_branch(m, PART_COUNT_SWITCH + 0x0C + 4 * n))
        out.append((n, lst, count))
    return out


GROUPED_PARTS = {54, 55}   # costume upper / lower


# CAW texture files (arm9 0x0209F85E format strings): <letter><folder>_<item>_<region>.nnstga under
# /3D/Character/Create/textures/<letter>/<folder>/ ; hair a<NN>_*, accessory e<NN>_* (+ 3D models in /imd).
# The menu thumbnails are not separate files (no icon paths in arm9/ov6), so these are the files the
# game builds the item - and most likely its thumbnail - from.
TEX_ROOT = "/3D/Character/Create/textures/"
# texture segment per attire field (both sides are listed, the game mirrors with L/R):
# arm 1 shoulder, 2 elbow, 3 wrist, 4 hand; foot 1 thigh, 2 knee, 3 ankle, 4 foot; pants1 = trunks
ARM_REGION = {3: 1, 4: 1, 5: 1, 6: 1, 7: 2, 8: 2, 9: 2, 10: 2, 11: 2, 12: 2,
              13: 3, 14: 3, 15: 3, 16: 3, 17: 3, 18: 3, 19: 4, 20: 4, 21: 4, 22: 4}
TEX_REGION = {t: rf"_arm[LR]?{r}" for t, r in ARM_REGION.items()}
TEX_REGION.update({t: r"_pants1" for t in (23, 24, 25)})
TEX_REGION.update({t: rf"_foot[LR]?{r}" for r, ts in
                   ((1, (26, 27, 28, 29)), (2, range(30, 36)), (3, range(36, 42)), (4, range(42, 46)))
                   for t in ts})
TEX_LETTER = {46: "h", 47: "h", 48: "h", 49: "h", 52: "h", 50: "s", 51: "s",
              53: "a", 56: "e", 54: "j", 55: "p", 57: "k"}


class CawFiles:
    def __init__(self, paths):
        self.by_dir = {}
        for p in paths:
            if p.startswith("/3D/Character/Create/"):
                d, f = p.rsplit("/", 1)
                self.by_dir.setdefault(d.lower(), []).append(p)

    def _match(self, d, prefix):
        return sorted(p for p in self.by_dir.get(d.lower(), [])
                      if p.rsplit("/", 1)[1].lower().startswith(prefix.lower()))

    def for_item(self, n, folder, item):
        """(texture files, model files) for one menu record"""
        letter = TEX_LETTER.get(n)
        if n == 53:          # hair: number sits in the folder field
            return (self._match(TEX_ROOT + "a", f"a{folder:02d}_"),
                    self._match("/3D/Character/Create/imd", f"a{folder:02d}_"))
        if n == 56:
            return (self._match(TEX_ROOT + "e", f"e{folder:02d}_"),
                    self._match("/3D/Character/Create/imd", f"e{folder:02d}"))
        if n == 57:
            return self._match(TEX_ROOT + "k", f"k{folder:02d}_{item:02d}_"), []
        if letter is None:   # attire: base lists (folder 1/2, and the top's garments) are b, parts are s
            base = n == 0 or n == 23 or n in BODY_BASE_TYPES
            letter = "b" if base and (n == 0 or folder in (1, 2)) else "s"
        files = self._match(f"{TEX_ROOT}{letter}/{folder:02d}", f"{letter}{folder:02d}_{item:02d}_")
        region = TEX_REGION.get(n)
        if region:           # limb / trunks fields only use their own segment (both sides listed)
            files = [f for f in files if re.search(rf"{region}\.nnstga$", f, re.I)] or files
        return files, []


def caw_part_rows(m, cas=None, b_cards=None, caw_files=None):
    """one row per menu entry, plus a short per-part summary.
    cas = msg_cas English lines (for names), b_cards = {b index: card name}"""
    rows, summary = [], []
    lists = list(caw_part_lists(m))
    pattern_names = {}
    if cas:   # pattern names hang off the folder-2 records of part type 3 (shoulder base)
        _, lst3, count3 = lists[3]
        pattern_names = pattern_item_names(cas, [m.read(lst3 + 8 * i, 8)[1] for i in range(count3)
                                                  if m.read(lst3 + 8 * i, 8)[0] == 2])
    for n, lst, count in lists:
        recs = [m.read(lst + 8 * i, 8) for i in range(count)]
        # lists that start with a "None" entry store it as item 0 (e.g. 02 00 / 00 00)
        has_none = count > 1 and (recs[0][:2] == b"\0\0" or
                                  (recs[0][1] == 0 and recs[1][0] == recs[0][0]))
        name, tex = HEAD_PARTS.get(n, (OTHER_PARTS.get(n, f"part_{n:02d}"), None))
        if n in ATTIRE_AREAS:
            name = "_".join(ATTIRE_AREAS[n])
        names = []
        if cas and n not in CAS_NAMES:
            names = upper_names(n, recs, cas, pattern_names)
        if cas and n in CAS_NAMES:
            for a, b in CAS_NAMES[n]:
                names += [cas[k].strip() for k in range(a, b + 1)]
        summary.append({"type": n, "save_offset_in_slot": f"+0x{0x0C + 4 * n:02X}", "name": name,
                        "list_addr": f"0x{lst:08X}", "entries": count, "has_none": has_none,
                        "patterns_per_base": "", "body_type_base": "yes" if n in BODY_BASE_TYPES else "",
                        "pairs_with": PART_PAIRS.get(n, "")})
        # upper/lower costume menus are two-level: base (byte 0) then pattern (n-th entry of that base)
        grouped = n in GROUPED_PARTS
        seen = {}
        if grouped:
            for r in recs:
                seen[r[0]] = seen.get(r[0], 0) + 1
            summary[-1]["patterns_per_base"] = "/".join(str(seen[k]) for k in sorted(seen))
            seen = {}
        for i, r in enumerate(recs):
            none = has_none and i == 0
            if grouped:
                seen[r[0]] = seen.get(r[0], 0) + 1
            # hair / accessory keep the item in byte 0, everything else in byte 1
            item = r[0] if n in (53, 56) else r[1]
            row = {
                "type": n, "name": name,
                "menu": i if has_none else i + 1,       # what the in-game counter shows
                "menu_name": names[i] if i < len(names) else "",
                "base": r[0] if grouped else "",
                "pattern": seen[r[0]] if grouped else "",
                "byte0": r[0], "byte1": r[1],
                "save_id": "0x0000" if none else "0x0083" if (n == 23 and r[:2] == b"\x01\x00") else
                           f"0x{(r[1] << 7) | (r[0] << 1) | 1:04X}",
                "unlock_byte": f"0x{r[2]:02X}",          # 0xFF = available from the start
                "unlock_card": "" if r[2] == 0xFF else
                               f"b{extras_art_index(r[2])} " + (b_cards or {}).get(extras_art_index(r[2]), ""),
                "unlock_extras_no": "" if r[2] == 0xFF else r[2] + 1,   # its number in the Cards > Extras list
                "flags": f"0x{r[3]:02X}",
                # part slots: 'paint' (folder 3/4 body paint / logos) or 'item' (accessory, pad, belt, boots...).
                # Part 1 + Part 2 of one area can hold one of each, not two of a kind (see PART_PAIRS)
                "part_kind": "" if none or n not in PART_PAIRS else
                             ("paint" if r[0] in PAINT_FOLDERS else "item"),
                # bit 0x40 on a base pattern = removes / greys out that area's Part 1 and 2 (Metallic)
                "blocks_parts": "yes" if r[3] & 0x40 else "",
                # bit 0x80 = this item brings its own default colour (1-based, like the menu). Items without it
                # still have the colour menu (tested: Body Paint 11, flag 0, took a set colour in game)
                "default_tone": r[4] + 1 if r[3] & 0x80 else "",
                "default_brilliance": r[5] + 1 if r[3] & 0x80 else "",
                "default_brightness": r[6] + 1 if r[3] & 0x80 else "",
                "texture": "" if none or not tex else
                           "/3D/Character/Create/textures/" + tex.format(item),
            }
            if caw_files is not None:
                if n == 23 and r[0] == 1 and r[1] == 0:
                    # trunks None is stored as folder 1 item 1 (any body type) = the one bare-skin trunks texture
                    texs, models = caw_files.for_item(n, 1, 1)
                elif none or (r[0] == 1 and n in BODY_BASE_TYPES + [0] and r[1] == 0):
                    texs, models = [], []    # bare skin: item = body type (b01_0N), see BODY_TYPE_ITEM
                else:
                    texs, models = caw_files.for_item(n, r[0], r[1])
                row["texture"] = texs[0] if texs else row["texture"]
                row["texture_files"] = ";".join(texs)
                row["texture_count"] = len(texs)
                row["model_files"] = ";".join(models)
            rows.append(row)
    return rows, summary


def dump(folder, out):
    os.makedirs(out, exist_ok=True)
    m, ovs = load(folder, [3, 5, 15])

    names = find_msg_motion(folder)
    if not names:
        print("  (no msg_motion.msg in the folder - skipping taunt/entrance names)")
    roster = char_rows(m, ROSTER, ROSTER_COUNT, 0, names)
    # 30 u32s at 0x0209BCFC = roster IDs in A-Z order. Superstar cards (category c)
    # and their msg_card/msg_name text follow this order, not the roster order.
    az = struct.unpack("<30I", m.read(ALPHA_ORDER, 120))
    az_order = list(az)
    for pos, rid in enumerate(az):
        roster[rid]["az_position(card c index)"] = pos
    write_csv(os.path.join(out, "roster.csv"), roster)
    write_csv(os.path.join(out, "moves.csv"), move_db(names))
    write_csv(os.path.join(out, "npcs.csv"), char_rows(m, NPCS, NPC_COUNT, 39, names))
    shorts = [r["short_name"] for r in roster]

    arenas = []
    for i in range(ARENA_COUNT):
        name_p, code_p = struct.unpack("<II", m.read(ARENAS + i * 8, 8))
        code = m.cstr(code_p)
        arenas.append({
            "index": i, "name": m.cstr(name_p), "code": code,
            "apron": f"/3D/BG/Texture/Apron/{code}_Ap.nnstga",
            "ringpost": f"/3D/BG/Texture/Ringpost/{code}_Ri.nnstga",
            "stair": f"/3D/BG/Texture/Stair/{code}_St.nnstga",
            "rope": f"/3D/BG/Texture/Rope/{code}_Ro.nnstga",
            # each stage is a .mpf + .nsbtx pair
            "stage_entrance": f"/3D/BG/EntranceStage/Entrance/{code}_E",
            "stage_battle": f"/3D/BG/EntranceStage/Battle/{code}_B",
            "stage_ambulance": f"/3D/BG/EntranceStage/Ambulance/{code}_A",
        })
    write_csv(os.path.join(out, "arenas.csv"), arenas)

    remap = struct.unpack("<31H", m.read(MUSIC_REMAP, 62))
    ma = struct.unpack("<31I", m.read(MUSIC_A, 124))
    mb = struct.unpack("<31I", m.read(MUSIC_B, 124))
    music = []
    for cid in range(31):
        who = shorts[cid] if cid < 30 else "all CAWs (IDs 30-38)"
        trk = remap[cid]
        music.append({"char_id": cid, "who": who, "track": trk,
                      "file": f"/sound/BGM_entrance_{trk:02d}.ogg",
                      "track_value_A": ma[trk], "track_value_B": mb[trk]})
    write_csv(os.path.join(out, "music.csv"), music)

    m15 = ovs[15]
    ents = []
    for i in range(31):
        dur, cam, ncam, light, nlight = struct.unpack("<f4I", m15.read(ENT_MAIN + i * 20, 20))
        row = {"index": i, "who": shorts[i] if i < 30 else "#30 (CAW/generic?)",
               "float+0(length? frames)": dur,
               "cam_A_ptr": f"{cam:08X}", "cam_A_count": ncam,
               "light_A_ptr": f"{light:08X}", "light_A_count": nlight}
        for label, t in [("cam_B", ENT_CAM2), ("light_B", ENT_LIGHT2),
                         ("events_1", ENT_EVT1), ("events_2", ENT_EVT2)]:
            p, n = struct.unpack("<II", m15.read(t + i * 8, 8))
            row[label + "_ptr"] = f"{p:08X}"
            row[label + "_count"] = n
        ents.append(row)
    write_csv(os.path.join(out, "entrances.csv"), ents)

    m3 = ovs[3]
    # card text, if the msg folder is around (msg_card.msg and season/msg_name.msg)
    cmsg = nmsg = None
    b_by_name = {}
    if find_file(folder, "msg_card.msg") and find_file(folder, "msg_name.msg"):
        cmsg = [r[1] for r in read_msg(find_file(folder, "msg_card.msg"))]
        nmsg = [r[1] for r in read_msg(find_file(folder, "msg_name.msg"))]
        b_by_name = {clean_card_name(nmsg[k]): nmsg[k].strip() for k in range(57, 167) if k < len(nmsg)}
    cards = []
    for cat, (t, n) in CARD_TABLES.items():
        for i in range(n):
            sheet, cell = m3.read(t + i * 2, 2)
            s = extras_save_index(i) if cat == "b" else i      # place in the in-game list = index in the save
            name, cnt, ob, nw = CARD_SAVE[cat]
            row = {"category": cat, "index": i, "sheet": CARD_SHEET_NAMES[sheet],
                   "cell": cell,
                   "ncgr": f"/2D/picture/card/VTA_card_a_{CARD_SHEET_NAMES[sheet]}.NCGR",
                   "menu": name, "menu_no": s + 1,
                   "save_count_at": f"0x{cnt + s:03X}",
                   "save_obtained_bit": f"0x{ob + s // 8:03X} bit {s % 8}",
                   "save_new_bit": f"0x{nw + s // 8:03X} bit {s % 8}"}
            if cmsg:
                row.update(card_text(cat, i, cmsg, nmsg, roster, az_order, b_by_name))
            cards.append(row)
    write_csv(os.path.join(out, "cards.csv"), cards)

    # Story Mode weeks: the save keeps the week (story record +0x0A); chapter and show follow from it
    sub = find_file(folder, "msg_subtitle.msg")
    if sub:
        st = [r[1] for r in read_msg(sub)]
        weeks = [{"week": w, "chapter": st[60 + w].replace("Chapter ", "") if 60 + w < 108 else "",
                  "show": st[w].strip()} for w in range(60)]
        write_csv(os.path.join(out, "story_weeks.csv"), weeks)

    m5 = ovs[5]
    talk = [{"index": i, "folder": m5.cstr(m5.u32(SEASON_TALK + i * 4))} for i in range(37)]
    write_csv(os.path.join(out, "season_talk.csv"), talk)

    cas = None
    if find_file(folder, "msg_cas.msg"):
        cas = [r[1] for r in read_msg(find_file(folder, "msg_cas.msg"))]
    b_cards = {int(c["index"]): c.get("name", "") for c in cards if c["category"] == "b"}
    paths = rom_paths(folder)
    if paths is None:
        print("  (no fnt.bin/fat.bin or rom_file_list.csv in the folder - caw_parts.csv gets no texture_files)")
    parts, part_summary = caw_part_rows(m, cas, b_cards, CawFiles(paths) if paths else None)
    write_csv(os.path.join(out, "caw_part_types.csv"), part_summary)
    write_csv(os.path.join(out, "caw_parts.csv"), parts)


LANGS = ["japanese", "english", "german", "french", "spanish", "italian", "slot6(empty)", "english_2"]


def msg(folder, out):
    """dump every .msg we can find into one big spreadsheet-friendly CSV"""
    os.makedirs(out, exist_ok=True)
    rows = []
    for root, _, names in sorted(os.walk(folder)):
        for n in sorted(names):
            if not n.endswith(".msg"):
                continue
            path = os.path.join(root, n)
            rel = os.path.relpath(path, folder).replace(os.sep, "/")
            try:
                recs = read_msg(path)
            except Exception as e:  # one weird file shouldn't kill the whole run
                print(f"  skipped {rel}: {e}")
                continue
            for i, rec in enumerate(recs):
                row = {"file": rel, "record": i}
                for k, txt in enumerate(rec):
                    # keep newlines visible so the CSV stays one line per string
                    row[LANGS[k] if k < len(LANGS) else f"slot{k}"] = txt.replace("\n", "\\n")
                rows.append(row)
    write_csv(os.path.join(out, "msg_text.csv"), rows)


def files(folder, out):
    """
    fnt.bin = folder/name tree, fat.bin = where each file sits in the ROM.
    Walk the tree and write one row per file.
    """
    os.makedirs(out, exist_ok=True)
    write_csv(os.path.join(out, "rom_file_list.csv"), list_rom_files(folder))


def list_rom_files(folder):
    """rows of file_id / path / size / rom_offset from fnt.bin + fat.bin"""
    fnt = open(os.path.join(folder, "fnt.bin"), "rb").read()
    fat = open(os.path.join(folder, "fat.bin"), "rb").read()
    rows = []

    def walk(dir_id, prefix):
        # each folder gets 8 bytes up front: where its name list starts + first file id
        sub_off, file_id, _ = struct.unpack_from("<IHH", fnt, (dir_id & 0xFFF) * 8)
        p = sub_off
        while True:
            t = fnt[p]; p += 1
            if t == 0:                      # end of this folder
                break
            name = fnt[p:p + (t & 0x7F)].decode("latin-1"); p += t & 0x7F
            if t & 0x80:                    # it's a subfolder - id follows
                sub = struct.unpack_from("<H", fnt, p)[0]; p += 2
                walk(sub, prefix + name + "/")
            else:
                start, end = struct.unpack_from("<II", fat, file_id * 8)
                rows.append({"file_id": file_id, "path": "/" + prefix + name,
                             "size": end - start, "rom_offset": f"{start:08X}"})
                file_id += 1

    walk(0xF000, "")                        # 0xF000 = the root folder
    rows.sort(key=lambda r: r["path"].lower())
    return rows


def rom_paths(folder):
    """every file path in the ROM: from fnt.bin/fat.bin, else a rom_file_list.csv in the folder; None if neither"""
    if os.path.exists(os.path.join(folder, "fnt.bin")) and os.path.exists(os.path.join(folder, "fat.bin")):
        return [r["path"] for r in list_rom_files(folder)]
    f = find_file(folder, "rom_file_list.csv")
    if f:
        return [r["path"] for r in csv.DictReader(open(f, newline=""))]
    return None


def unpack(folder, out):
    """
    Write decompressed copies + a y9.bin that says "not compressed".
    The idea: the game happily loads uncompressed code if the headers say so,
    which saves us writing a BLZ compressor. Standard trick, but UNTESTED here.
    """
    os.makedirs(out, exist_ok=True)
    y9 = bytearray(open(os.path.join(folder, "y9.bin"), "rb").read())

    arm9 = bytearray(blz_decompress(open(os.path.join(folder, "arm9.bin"), "rb").read()))
    # module params +0x14 = "compressed static end". 0 means "not compressed".
    magic = struct.unpack_from("<II", arm9, MODULE_PARAMS_OFF + 0x1C)
    if magic != (0xDEC00621, 0x2106C0DE):
        sys.exit("arm9 module params not where expected - different version?")
    struct.pack_into("<I", arm9, MODULE_PARAMS_OFF + 0x14, 0)
    open(os.path.join(out, "arm9.bin"), "wb").write(arm9)
    print(f"  arm9.bin -> {len(arm9):#x} bytes (compressed-end field zeroed)")

    for ov in range(len(y9) // 32):
        raw = open(os.path.join(folder, f"overlay9_{ov}"), "rb").read()
        dec = blz_decompress(raw)
        open(os.path.join(out, f"overlay9_{ov}"), "wb").write(dec)
        # last word of each entry: low 24 bits = compressed size, bit 24 = compressed flag
        struct.pack_into("<I", y9, ov * 32 + 0x1C, 0)
    open(os.path.join(out, "y9.bin"), "wb").write(y9)
    print(f"  {len(y9) // 32} overlays decompressed, y9.bin flags cleared")
    print("  NOTE: rebuild with ndstool and test in DeSmuME before trusting this.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["dump", "unpack", "files", "msg"])
    ap.add_argument("folder", help="folder with arm9.bin, y9.bin, overlay9_N (and fnt.bin/fat.bin for 'files')")
    ap.add_argument("-o", "--out", default=None)
    a = ap.parse_args()
    out = a.out or os.path.join(a.folder, "svr_" + a.command)
    if os.path.abspath(out) == os.path.abspath(a.folder):
        sys.exit("pick a different output folder so we don't overwrite your originals")
    {"dump": dump, "unpack": unpack, "files": files, "msg": msg}[a.command](a.folder, out)
