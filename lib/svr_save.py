#!/usr/bin/env python3
"""
svr_save.py - read / edit / re-checksum WWE SmackDown vs. Raw 2010 (NDS) saves.

Works on DeSmuME .dsv files (keeps the footer DeSmuME tacks on the end) and on
plain raw .sav files.

    python svr_save.py show  my.dsv
    python svr_save.py set   my.dsv -o out.dsv --slot 1 --power 10 --brand SD --name BOB --entrance 7
    python svr_save.py set   my.dsv -o out.dsv --move finisher_inside=FG362 --move taunt=TA10
    python svr_save.py fix   my.dsv -o out.dsv      (just recompute the checksums)
    python svr_save.py export my.dsv -o my.json      (every known value -> editable JSON)
    python svr_save.py import my.json -o new.dsv     (JSON -> save, checksums recomputed)
    (--export / --import work too, e.g.  python svr_save.py --export my.dsv -o my.json)

  Move one CAW between saves (slots are numbered 1-3 like the in-game Original 1-3):
    python svr_save.py --export-caw 1 ryback.dsv -o ryback.caw.json
    python svr_save.py --import-caw 2 fiend.dsv --caw ryback.caw.json -o fiend_new.dsv
    (export-caw / import-caw with --slot N work too)
  If the target slot already holds a CAW you're asked before it's overwritten (-y skips the question).

  Cards (numbers are the position in the in-game list, 1 = first):
    python svr_save.py cards my.dsv                                  (list every card)
    python svr_save.py cards my.dsv -o out.dsv --unlock all          (every card, count 1)
    python svr_save.py cards my.dsv -o out.dsv --unlock arenas --unlock match --count 5
  Extras and Profile cards are permanent: count is 1 when obtained, 0 when not (always kept in step).
  Match cards are used up in matches: count 0-99 (the game cuts anything higher to 99).
    python svr_save.py cards my.dsv -o out.dsv --card match:13=2 --card extras:28=1 --lock extras:20
    python svr_save.py cards my.dsv -o out.dsv --clear-new           (remove the NEW tags)
  Groups for --unlock: all, match, extras, profile, arenas (Extras 1-25), caw (26-45), moves (46-110).

  Story Mode (slots 1-3 like the Story Mode menu). Only money, the 4 stats, main health, the Story
  card set and the Story CAW can be changed; story progress (chapter, day, events...) is left alone:
    python svr_save.py story my.dsv                                  (show the Story saves)
    python svr_save.py story my.dsv -o out.dsv --slot 1 --money 50000 --heal
    python svr_save.py story my.dsv -o out.dsv --slot 1 --power 8 --speed 6 --health 120
    python svr_save.py story my.dsv -o out.dsv --slot 1 --unlock profile --card match:3=5
  The Story card commands take match / profile / all (--unlock, --lock, --card, --clear-new, --no-new),
  like the cards command does for the main collection.

The JSON keeps every byte we haven't decoded yet as hex, so export -> import
gives back the exact same file. Edit the named values, leave the hex alone
(unless you know what you're poking).

Names: move / entrance / music names come from moves.csv (svr_tables.py dump). It's found on its own
in this script's folder, the current folder, or a subfolder of either (dump13/ ...); --tables DIR picks
one, --motion path/to/msg_motion.msg reads the ROM text instead. Moves also need svr_tables.py next to
this script (that's where the move slot list lives). Move labels = the column names in roster.csv.

Save layout (8 KB EEPROM). No encryption, no compression - just CRC32s:

    0x000  "SAVEDATA@WWE2010-SmackDownVSRAW-"   magic, 32 bytes
    0x020  u32 CRC32 of 0x024..0x07F            (header checksum - covers the other CRCs too)
    0x024  u32 CRC32 of 0x080..0x17F            (cards / records block)
    0x028  used bytes: 0x28+N for CAW record N (0-8), 0x31+N for Story record N (0-2)
    0x034  u32 CRC32 of CAW record N at 0x34 + 4*N (N = 0-8)
    0x058  u32 CRC32 of Story record N at 0x58 + 4*N (N = 0-2)
    0x080  cards / record table block, 256 bytes
    0x180  9 CAW records, 0x180 bytes each, at 0x180 + 0x180*N:
             0-2 = Original 1-3, 3-5 = the CAW of Story save 1-3, 6-8 = never used
    0xF00  3 Story progress records, 0x1A0 bytes each: 0xF00, 0x10A0, 0x1240

Section table, sizes and CRC slots confirmed in the game's save code (arm9 0x0206A040...).

Always the standard zlib CRC32 (same as Python's zlib.crc32).
"""
import argparse
import csv
import glob
import json
import struct
import sys
import os
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from svr_tables import MOVESET, MOVE_CATS, decode_moveset, read_msg, ENTRANCE_NAMES_AT
except ImportError as e:  # still works without it, you just don't get move names / --move
    MOVESET = None
    ENTRANCE_NAMES_AT = 799   # msg_motion[799 + roster ID], same as svr_tables.py
    TABLES_ERROR = str(e)
else:
    TABLES_ERROR = None


def find_tables(explicit=None):
    """the folder with svr_tables.py's moves.csv: --tables DIR, else this script's folder, the current
    folder, or the newest subfolder of either that has one (e.g. dump13/)"""
    if explicit:
        d = explicit if os.path.isdir(explicit) else os.path.dirname(explicit) or "."
        if not os.path.isfile(os.path.join(d, "moves.csv")):
            sys.exit(f"--tables: no moves.csv in {d}")
        return d
    bases = list(dict.fromkeys([os.path.dirname(os.path.abspath(__file__)), os.getcwd()]))
    for b in bases:
        if os.path.isfile(os.path.join(b, "moves.csv")):
            return b
    subs = [os.path.dirname(f) for b in bases for f in glob.glob(os.path.join(b, "*", "moves.csv"))]
    return max(subs, key=lambda d: os.path.getmtime(os.path.join(d, "moves.csv"))) if subs else None


def load_names(folder):
    """moves.csv (svr_tables.py dump) -> the msg_motion text list, indexed by msg_motion_index.
    That's every move name plus the entrance / music names (msg_motion 799-829)."""
    path = os.path.join(folder, "moves.csv")
    for enc in ("utf-8-sig", "cp1252"):      # cp1252 = the file was re-saved by Excel
        try:
            with open(path, encoding=enc, newline="") as f:
                rows = list(csv.DictReader(f))
            break
        except UnicodeDecodeError:
            continue
    names = {}
    for row in rows:
        try:
            names[int(row["msg_motion_index"])] = row["name"] or ""
        except (KeyError, ValueError, TypeError):
            continue
    if not names:
        return None
    out = [""] * (max(names) + 1)
    for k, v in names.items():
        out[k] = v
    return out

MAGIC = b"SAVEDATA@WWE2010-SmackDownVSRAW-"
DSV_TAG = b"|<--Snip above here"     # DeSmuME footer starts with this

SLOT_BASE, SLOT_SIZE, SLOT_COUNT = 0x180, 0x180, 3
CAW_RECORDS = 9                 # 0-2 Original 1-3, 3-5 Story save CAWs, 6-8 unused
STORY_CAW_FIRST = 3             # Story save N (0-2) keeps its CAW in CAW record 3 + N
STORY_BASE, STORY_SIZE, STORY_COUNT = 0xF00, 0x1A0, 3
STORY_USED = 0x31               # used byte of Story record N at 0x31 + N
STORY_CRC = 0x58                # CRC32 of Story record N at 0x58 + 4*N
STORY_END = STORY_BASE + STORY_SIZE * STORY_COUNT   # 0x13E0, nothing after this so far


def rec_off(n):
    """file offset of CAW record n (0-8)"""
    return SLOT_BASE + n * SLOT_SIZE


def story_off(n):
    return STORY_BASE + n * STORY_SIZE


# 0x080 block: cards and the record table (arm9 0x0206A680 builds it, 0x0206013C... load it)
# The game keeps one card object per category: counts (u8, capped at 99 when loaded), an
# "obtained" bitfield (set the first time a card is won; the Play mode arena list checks it)
# and a "NEW" bitfield (set together with obtained, cleared when the card is looked at).
CARD_CATS = {   # category -> (count array, number of cards, obtained bits, NEW bits)
    "match":   (0x118, 18, 0x12C, 0x130),
    "extras":  (0x088, 110, 0x0F8, 0x108),
    "profile": (0x134, 30, 0x154, 0x158),
}
CARD_BITS_LEN = {"match": 4, "extras": 16, "profile": 4}
CARD_PADDING = [(0xF6, 0xF8), (0x12A, 0x12C), (0x152, 0x154)]   # unused bytes inside the card object
CARD_MAX = 99
RECORDS_AT = 0x15C   # 4 difficulties x (wins, losses, draws), u8 each, capped at 99 (arm9 0x02036FE0)
RECORD_ROWS = ["easy", "normal", "hard", "multi_card_play"]
EXTRAS_GROUPS = {"arenas": range(0, 25), "caw": range(25, 45), "moves": range(45, 110)}
# names in save order = the order the Cards menu shows them (msg_name.msg 37.., 57.., 167..)
CARD_NAMES = {
    "match": ['Instant Kickout', 'Submission Escape', 'Instant Get Up', 'Instant Recovery', 'Steal Finisher',
              'Steal Taunt', 'Automatic Reversal', 'Full Finisher Gauge', 'Run In', 'Card Disappear', 'Heal',
              'Unblockable', 'Automatic Back Grapple', 'Strike Boost', 'Grapple Boost', 'Finisher Gauge Increase',
              'Foreign Object Boost', 'Tadpole Splash'],
    "extras": ['Judgment Day', 'Night of Champions', 'The Great American Bash', 'SummerSlam', 'Unforgiven',
               'No Mercy', 'Survivor Series', 'Armageddon', 'Royal Rumble', 'No Way Out', 'WrestleMania 25',
               'RAW Parking Lot', 'SmackDown Parking Lot', 'ECW Parking Lot', 'RAW Locker Room',
               'SmackDown Locker Room', 'ECW Locker Room', 'RAW Backstage', 'SmackDown Backstage', 'ECW Backstage',
               'Hospital', 'Construction', 'Home', 'Home (Modern)', 'Home (Classic)',
               'Hairstyle 23', 'Hairstyle 27', 'Eyebrows 19', 'Face paint 55 and 56', 'Face paint 57',
               'Accessory 30', 'Accessory 40', 'Accessory 15, 16 and 17', 'Accessory 46', 'Accessory 47, 48, and 49',
               'Animal Costume', 'Long Sleeve: Gi', 'Long Sleeve: Military Uniform', 'Satin Jacket',
               'One-Shoulder Singlet', 'Front Body Paint 16', 'Back Body Paint 13, 14, and 15', 'Accessory 12',
               'Long Pants 1: 14', 'Long Pants 2: 12',
               'RKO', 'Chokeslam', 'Samoan Spike', 'Celtic Cross', 'Go 2 Sleep', 'Kneeling Chokeslam',
               'Tombstone Piledriver Pin', 'Ankle Lock', 'Attitude Adjustment', 'Belly to Back Inverted Slam Pin',
               'Stunner', 'Twist of Fate', 'Playmaker', 'Side Effect', 'Standing Moonsault Side Slam', 'Showstopper',
               'Batista Bomb', 'Codebreaker', 'Moonlight Drive', 'Pedigree', 'Mic Check', '619', 'Vertebreaker',
               'Paydirt', 'Reality Check', 'Gutwrench Powerbomb', 'Old School', "World's Strongest Slam",
               'Killswitch', 'Trouble in Paradise', 'Osaka Stunner', 'Electric Chair Wheelbarrow Facebuster',
               'Forward Russian Legsweep', 'Head Scissors Tornado DDT', 'Olympic Slam', 'Katahajime',
               'Head Scissors Takedown', 'Backstabber', 'Dream Street', 'Cross Rhodes', 'Sweet Chin Music',
               "Hell's Gate", 'Spear', 'Running Punt Kick', 'Corkscrew Scissors Kick', 'Acid Drop', 'Diamond Dust',
               'Springboard Float-Over DDT', 'Whisper in the Wind', 'Shattered Dreams', 'Super RKO',
               'Sliced Bread #2', 'Springboard Moonsault', 'Muscle Buster', 'Super Double Underhook Powerbomb',
               'Diving Neckbreaker', 'Diving Leg Drop Bulldog', 'Diving Hurricanrana', '450° Splash',
               'Ghetto Stomp', 'Moonsault Pin', 'Air Bourne', 'Flying Thrust Kick', 'Split-Legged Moonsault Pin',
               'Diving Salute Headbutt'],
    "profile": ['Batista', 'Big Show', 'Chris Jericho', 'Christian', 'CM Punk', 'Cody Rhodes', 'Edge',
                'Evan Bourne', 'Finlay', 'Jack Swagger', 'Jeff Hardy', 'John Cena', 'John Morrison', 'Kane',
                'Kofi Kingston', 'Mark Henry', 'Matt Hardy', 'Mr. Kennedy', 'Randy Orton', 'Rey Mysterio', 'R-Truth',
                'Santino Marella', 'Shawn Michaels', 'Shelton Benjamin', 'Ted DiBiase', 'The Miz', 'Triple H',
                'Umaga', 'Undertaker', 'Vladimir Kozlov'],
}

# Story progress record (0x1A0 bytes). Offsets inside the record.
S_USED = 0x00
S_TIME = 0x04       # u32 play time in seconds (menu shows hh:mm, capped at 99:59)
S_DAY = 0x09        # day of the week, 0 = Monday (a new Story save = 1 Tuesday, seen in game)
S_WEEK = 0x0A       # week 0.. : Chapter week//4 + 1 - week%4 + 1 (msg_subtitle 60 + week), show = msg_subtitle[week]
S_MONEY = 0xD0      # u32
S_HEALTH = 0xE0     # 5 bytes, full = 100 + 10 x Durability; the Condition icon is worked out from these
# Story record bytes not decoded yet, as (start, end). v9 decoded training points, Story cards and gym rankings.
STORY_UNKNOWN = [(0x01, 0x04), (0x08, 0x09), (0x0B, 0xD0), (0xD4, 0xD8), (0xE5, 0x11C), (0x12E, 0x130),
                 (0x156, 0x158), (0x160, 0x162), (0x192, STORY_SIZE)]
STORY_UNKNOWN_V8 = [(0x01, 0x04), (0x08, 0x09), (0x0B, 0xD0), (0xD4, 0xE0), (0xE5, STORY_SIZE)]   # v7 / v8 JSON
# training points (u16 each, storage order like the CAW stats): the sum of every session's score in that gym.
# Confirmed: each session adds its score (Jump Rope 345 -> +0xDC, Hindu Squats 420 -> +0xDE, Grappling Dummy
# 492 -> +0xDA, user saves 2026-12-06; Bench Press 525 -> +0xD8 in the Ryback save). Gym -> stat from msg_tutorial.
S_TRAIN = 0xD8
TRAIN_STATS = ("power", "submission", "speed", "durability")
# the Story card set (its own Match and Profile cards, same layout as the main collection, see CARD_CATS):
# count array, number of cards, obtained u32, NEW u32. Shop purchases land here (Instant Get Up -> +0x11E).
STORY_CARDS = {"match": (0x11C, 18, 0x130, 0x134), "profile": (0x138, 30, 0x158, 0x15C)}
# gym rankings: 4 gyms x 6 u16 = number ranking 1-3, then score ranking 1-3; 0xFFFF = empty ("---")
S_RANK = 0x162
GYMS = (("bench_press", "power"), ("jump_rope", "speed"), ("grappling_dummy", "submission"),
        ("hindu_squats", "durability"))
RANK_EMPTY = 0xFFFF
# the shows by week (msg_subtitle.msg 0-59)
STORY_SHOWS = (["ECW"] * 3 + ["Backlash"] + ["ECW"] * 3 + ["Judgment Day"] + ["ECW"] * 3 + ["Night Of Champions"]
               + ["ECW"] * 3 + ["The Great American Bash"] + ["RAW"] * 3 + ["SummerSlam"] + ["RAW"] * 3
               + ["Unforgiven"] + ["RAW"] * 3 + ["No Mercy"] + ["RAW"] * 3 + ["Survivor Series"] + ["RAW"] * 3
               + ["Unforgiven"] + ["RAW"] * 3 + ["No Mercy"] + ["RAW"] * 3 + ["Survivor Series"]
               + ["SmackDown"] * 3 + ["Armageddon"] + ["SmackDown"] * 3 + ["Royal Rumble"] + ["SmackDown"] * 3
               + ["No Way Out"] + ["SmackDown"] * 3 + ["WrestleMania"])
CONDITION_ICONS = ["0 red angry face (health <= 20%)", "1 orange frown (<= 40%)", "2 yellow-orange plain face (<= 60%)",
                   "3 yellow smile (<= 80%)", "4 white grin (> 80%)", "5 red X (two or more health values at 0)"]

# offsets inside one CAW slot (all confirmed by the one-change test saves)
F_USED = 0x00       # 1 = slot in use
F_BRAND = 0x01      # 0 RAW, 1 SmackDown, 2 ECW
F_POWER = 0x02      # attributes: game default 3, max 10
F_SUB = 0x03
F_SPEED = 0x04
F_DUR = 0x05
F_HEIGHT = 0x06     # height - 1   (menu 1-8, default 5)
F_BODY = 0x07       # body type - 1 (menu 1-5)
F_PARTS = 0x0C      # 58 x u32 part fields (attire + head), part type N at +0x0C + 4*N
F_SKIN = 0xF4       # skin colour: tone, brilliance, brightness (one byte each)
F_MOVES = 0xF8      # 28 x u16, same layout as the roster's move block
F_ENTRANCE = 0x130  # roster ID whose entrance you use (0 Batista = CAW default, Edge 7...)
F_MUSIC = 0x131     # same list; 30 = "Original" (the CAW default)
F_NAME = 0x132      # UTF-16LE, zero padded (length still unknown, 10 chars is safe)

HEAD_MENUS = {
    # name: (part type, list starts with None?, save id for each menu entry in menu order)
    "face": (46, False, [0x83, 0x583, 0x203, 0x703, 0x183, 0x683, 0x283, 0x783, 0x303, 0x383, 0x403, 0x483, 0x503]),
    "eyebrows": (47, True, [0x0, 0x85, 0x105, 0x185, 0x205, 0x285, 0x305, 0x385, 0x405, 0x485, 0x505, 0x585, 0x605, 0x685, 0x705, 0x805, 0x885, 0x905, 0x985, 0xA05]),
    "eyes": (52, False, [0x87, 0x107, 0x187, 0x207, 0x287, 0x307, 0x387, 0x407, 0x487, 0x507, 0x587, 0x607, 0x687]),
    "mouth": (48, True, [0x0, 0x89, 0x109, 0x189, 0x209, 0x289, 0x309, 0x389, 0x409]),
    "facial_hair": (49, True, [0x0, 0x8B, 0x10B, 0x18B, 0x20B, 0x28B, 0x30B, 0x38B, 0x40B, 0x48B, 0x50B, 0x58B, 0x60B, 0x68B, 0xF0B, 0x70B, 0x78B, 0x80B, 0xF8B, 0x88B, 0x90B, 0x98B, 0xA0B, 0xA8B, 0xB0B, 0xB8B, 0xC0B, 0xC8B, 0xD0B, 0xD8B, 0xE0B, 0xE8B]),
    "face_paint": (51, True, [0x0, 0x83, 0x103, 0x183, 0x203, 0x283, 0x303, 0x383, 0x403, 0x483, 0x503, 0x583, 0x603, 0x683, 0x703, 0x783, 0x803, 0x883, 0x903, 0x983, 0xA03, 0xA83, 0xB03, 0xB83, 0xC03, 0xC83, 0xD03, 0xD83, 0xE03, 0xE83, 0xF03, 0xF83, 0x1003, 0x1083, 0x1103, 0x1183, 0x1203, 0x1283, 0x1303, 0x1383, 0x1403, 0x1483, 0x1503, 0x1583, 0x1603, 0x1E83, 0x1683, 0x1C83, 0x1D03, 0x1D83, 0x1E03, 0x1703, 0x1783, 0x1803, 0x1883, 0x1903, 0x1983, 0x1A03, 0x1A83, 0x1B03, 0x1B83, 0x1C03]),
    "mask": (50, True, [0x0, 0x85, 0x105, 0x185, 0x205, 0x285, 0x305, 0x385, 0x405, 0x485, 0x505, 0x585, 0xC05, 0x605, 0x685, 0x705, 0x785, 0x805, 0x885, 0x905, 0x985, 0xA05, 0xA85, 0xB05, 0xB85]),
    "hair": (53, True, [0x0, 0x3, 0x5, 0x7, 0x9, 0xB, 0xD, 0xF, 0x11, 0x13, 0x15, 0x3D, 0x17, 0x19, 0x1B, 0x1D, 0x33, 0x37, 0x1F, 0x21, 0x23, 0x25, 0x27, 0x31, 0x35, 0x41, 0x29, 0x3F, 0x2B, 0x2D, 0x39, 0x2F, 0x3B]),
    "accessory": (56, True, [0x0, 0x3, 0x5, 0x7, 0x9, 0xB, 0xD, 0xF, 0x11, 0x13, 0x15, 0x17, 0x19, 0x1B, 0x61, 0x4B, 0x4D, 0x4F, 0x5D, 0x5F, 0x51, 0x1D, 0x1F, 0x21, 0x23, 0x25, 0x45, 0x49, 0x27, 0x29, 0x2B, 0x2D, 0x2F, 0x47, 0x63, 0x31, 0x33, 0x35, 0x37, 0x39, 0x3B, 0x3D, 0x3F, 0x41, 0x43, 0x5B, 0x53, 0x55, 0x57, 0x59]),
}

# Every part field is one u32:
#   bits  0-13  part id = (item << 7) | (folder << 1) | 1   (0 = None)
#   bits 14-19  tone - 1
#   bits 20-25  brilliance - 1
#   bits 26-31  brightness - 1
# The menu lists above come from arm9 (svr_tables.py dump -> caw_parts.csv).
HEAD_TYPES = {v[0] for v in HEAD_MENUS.values()}
HEAD_NAMES = {   # menu names from msg_cas, in menu order (svr_tables.py dump -> caw_parts.csv)
    "face": ['Face 01', 'Face 02', 'Face 03', 'Face 04', 'Face 05', 'Face 06', 'Face 07', 'Face 08', 'Face 09', 'Face 10', 'Face 11', 'Face 12', 'Face 13'],
    "eyebrows": ['None', 'Eyebrows 01', 'Eyebrows 02', 'Eyebrows 03', 'Eyebrows 04', 'Eyebrows 05', 'Eyebrows 06', 'Eyebrows 07', 'Eyebrows 08', 'Eyebrows 09', 'Eyebrows 10', 'Eyebrows 11', 'Eyebrows 12', 'Eyebrows 13', 'Eyebrows 14', 'Eyebrows 15', 'Eyebrows 16', 'Eyebrows 17', 'Eyebrows 18', 'Eyebrows 19'],
    "eyes": ['Eyes 01', 'Eyes 02', 'Eyes 03', 'Eyes 04', 'Eyes 05', 'Eyes 06', 'Eyes 07', 'Eyes 08', 'Eyes 09', 'Eyes 10', 'Eyes 11', 'Eyes 12', 'Eyes 13'],
    "mouth": ['Default', 'Mouth 01', 'Mouth 02', 'Mouth 03', 'Mouth 04', 'Mouth 05', 'Mouth 06', 'Mouth 07', 'Mouth 08'],
    "facial_hair": ['None', 'Facial Hair 01', 'Facial Hair 02', 'Facial Hair 03', 'Facial Hair 04', 'Facial Hair 05', 'Facial Hair 06', 'Facial Hair 07', 'Facial Hair 08', 'Facial Hair 09', 'Facial Hair 10', 'Facial Hair 11', 'Facial Hair 12', 'Facial Hair 13', 'Facial Hair 14', 'Facial Hair 15', 'Facial Hair 16', 'Facial Hair 17', 'Facial Hair 18', 'Facial Hair 19', 'Facial Hair 20', 'Facial Hair 21', 'Facial Hair 22', 'Facial Hair 23', 'Facial Hair 24', 'Facial Hair 25', 'Facial Hair 26', 'Facial Hair 27', 'Facial Hair 28', 'Facial Hair 29', 'Facial Hair 30', 'Facial Hair 31'],
    "face_paint": ['None', 'Face Paint 01', 'Face Paint 02', 'Face Paint 03', 'Face Paint 04', 'Face Paint 05', 'Face Paint 06', 'Face Paint 07', 'Face Paint 08', 'Face Paint 09', 'Face Paint 10', 'Face Paint 11', 'Face Paint 12', 'Face Paint 13', 'Face Paint 14', 'Face Paint 15', 'Face Paint 16', 'Face Paint 17', 'Face Paint 18', 'Face Paint 19', 'Face Paint 20', 'Face Paint 21', 'Face Paint 22', 'Face Paint 23', 'Face Paint 24', 'Face Paint 25', 'Face Paint 26', 'Face Paint 27', 'Face Paint 28', 'Face Paint 29', 'Face Paint 30', 'Face Paint 31', 'Face Paint 32', 'Face Paint 33', 'Face Paint 34', 'Face Paint 35', 'Face Paint 36', 'Face Paint 37', 'Face Paint 38', 'Face Paint 39', 'Face Paint 40', 'Face Paint 41', 'Face Paint 42', 'Face Paint 43', 'Face Paint 44', 'Face Paint 45', 'Face Paint 46', 'Face Paint 47', 'Face Paint 48', 'Face Paint 49', 'Face Paint 50', 'Face Paint 51', 'Face Paint 52', 'Face Paint 53', 'Face Paint 54', 'Face Paint 55', 'Face Paint 56', 'Face Paint 57', 'Face Paint 58', 'Face Paint 59', 'Face Paint 60', 'Face Paint 61'],
    "mask": ['None', 'Mask 01', 'Mask 02', 'Mask 03', 'Mask 04', 'Mask 05', 'Mask 06', 'Mask 07', 'Mask 08', 'Mask 09', 'Mask 10', 'Mask 11', 'Mask 12', 'Mask 13', 'Mask 14', 'Mask 15', 'Mask 16', 'Mask 17', 'Mask 18', 'Mask 19', 'Mask 20', 'Mask 21', 'Mask 22', 'Mask 23', 'Mask 24'],
    "hair": ['None', 'Hairstyle 01', 'Hairstyle 02', 'Hairstyle 03', 'Hairstyle 04', 'Hairstyle 05', 'Hairstyle 06', 'Hairstyle 07', 'Hairstyle 08', 'Hairstyle 09', 'Hairstyle 10', 'Hairstyle 11', 'Hairstyle 12', 'Hairstyle 13', 'Hairstyle 14', 'Hairstyle 15', 'Hairstyle 16', 'Hairstyle 17', 'Hairstyle 18', 'Hairstyle 19', 'Hairstyle 20', 'Hairstyle 21', 'Hairstyle 22', 'Hairstyle 23', 'Hairstyle 24', 'Hairstyle 25', 'Hairstyle 26', 'Hairstyle 27', 'Hairstyle 28', 'Hairstyle 29', 'Hairstyle 30', 'Hairstyle 31', 'Hairstyle 32'],
    "accessory": ['None', 'Accessory 01', 'Accessory 02', 'Accessory 03', 'Accessory 04', 'Accessory 05', 'Accessory 06', 'Accessory 07', 'Accessory 08', 'Accessory 09', 'Accessory 10', 'Accessory 11', 'Accessory 12', 'Accessory 13', 'Accessory 14', 'Accessory 15', 'Accessory 16', 'Accessory 17', 'Accessory 18', 'Accessory 19', 'Accessory 20', 'Accessory 21', 'Accessory 22', 'Accessory 23', 'Accessory 24', 'Accessory 25', 'Accessory 26', 'Accessory 27', 'Accessory 28', 'Accessory 29', 'Accessory 30', 'Accessory 31', 'Accessory 32', 'Accessory 33', 'Accessory 34', 'Accessory 35', 'Accessory 36', 'Accessory 37', 'Accessory 38', 'Accessory 39', 'Accessory 40', 'Accessory 41', 'Accessory 42', 'Accessory 43', 'Accessory 44', 'Accessory 45', 'Accessory 46', 'Accessory 47', 'Accessory 48', 'Accessory 49'],
}
HEAD_UNLOCKS = {   # menu number -> item card that unlocks it
    "eyebrows": {19: 'b92 Eyebrows 19'},
    "face_paint": {55: 'b93 Face paint 55 and 56', 56: 'b93 Face paint 55 and 56', 57: 'b94 Face paint 57'},
    "hair": {23: 'b90 Hairstyle 23', 27: 'b91 Hairstyle 27'},
    "accessory": {15: 'b97 Accessory 15, 16 and 17', 16: 'b97 Accessory 15, 16 and 17', 17: 'b97 Accessory 15, 16 and 17', 30: 'b95 Accessory 30', 40: 'b96 Accessory 40', 46: 'b98 Accessory 46', 47: 'b99 Accessory 47, 48, and 49', 48: 'b99 Accessory 47, 48, and 49', 49: 'b99 Accessory 47, 48, and 49'},
}

COSTUME_MENUS = {
    # costume part: (part type, [(base name, [(save id, menu name, unlock card or ''), ...]), ...])
    # base = the first menu (0 = None), pattern = position inside that base's list (menu order)
    "upper": (54, [
        ('Short Sleeve', [
            (0x0083, 'Short Sleeve: Plain', ''),
            (0x0103, 'Short Sleeve: Colored', ''),
            (0x0183, 'Short Sleeve: Dress Shirt', ''),
            (0x0203, 'Short Sleeve: Collared', ''),
            (0x0283, 'Short Sleeve: Hawaiian 01', ''),
            (0x0303, 'Short Sleeve: Hawaiian 02', ''),
            (0x0383, 'Short Sleeve: Hawaiian 03', ''),
            (0x0403, 'Short Sleeve: Police Uniform', ''),
        ]),
        ('Long Sleeve 1', [
            (0x0085, 'Long Sleeve 1: Plain', ''),
            (0x0105, 'Long Sleeve: Colored', ''),
            (0x0185, 'Long Sleeve: Collared', ''),
            (0x0205, 'Long Sleeve: Tie', ''),
            (0x0285, 'Long Sleeve: Suit', ''),
            (0x0305, 'Long Sleeve: Chinese', ''),
            (0x0385, 'Long Sleeve: Gi', 'b101 Long Sleeve: Gi'),
            (0x0405, 'Long Sleeve: Police Uniform', ''),
            (0x0485, 'Long Sleeve: Military Uniform', 'b102 Long Sleeve: Military Uniform'),
        ]),
        ('Long Sleeve 2', [
            (0x0087, 'Long Sleeve 2: Plain', ''),
            (0x0107, 'Leather Jacket 01', ''),
            (0x0187, 'Leather Jacket 02', ''),
            (0x0407, 'Jacket 01', ''),
            (0x0207, 'Jacket 02', ''),
            (0x0287, 'Training Jacket 01', ''),
            (0x0307, 'Training Jacket 02', ''),
            (0x0387, 'Hoodie', ''),
            (0x0487, 'Satin Jacket', 'b103 Satin Jacket'),
        ]),
    ]),
    "lower": (55, [
        ('Shorts', [
            (0x0083, 'Shorts: 01', ''),
            (0x0103, 'Shorts: 02', ''),
            (0x0183, 'Shorts: 03', ''),
            (0x0203, 'Shorts: 04', ''),
            (0x0283, 'Shorts: 05', ''),
            (0x0303, 'Shorts: 06', ''),
            (0x0383, 'Shorts: 07', ''),
            (0x0403, 'Shorts: 08', ''),
            (0x0483, 'Shorts: 09', ''),
            (0x0503, 'Shorts: 10', ''),
            (0x0583, 'Shorts: 11', ''),
            (0x0603, 'Shorts: 12', ''),
            (0x0683, 'Shorts: 13', ''),
            (0x0703, 'Shorts: 14', ''),
            (0x0783, 'Shorts: 15', ''),
        ]),
        ('Short Pants', [
            (0x0085, 'Short Pants: 01', ''),
            (0x0105, 'Short Pants: 02', ''),
            (0x0185, 'Short Pants: 03', ''),
            (0x0205, 'Short Pants: 04', ''),
            (0x0285, 'Short Pants: 05', ''),
            (0x0305, 'Short Pants: 06', ''),
            (0x0385, 'Short Pants: 07', ''),
            (0x0405, 'Short Pants: 08', ''),
            (0x0485, 'Short Pants: 09', ''),
            (0x0505, 'Short Pants: 10', ''),
            (0x0585, 'Short Pants: 11', ''),
            (0x0605, 'Short Pants: 12', ''),
            (0x0685, 'Short Pants: 13', ''),
            (0x0705, 'Short Pants: 14', ''),
            (0x0785, 'Short Pants: 15', ''),
        ]),
        ('Long Pants 1', [
            (0x0087, 'Long Pants 1: 01', ''),
            (0x0107, 'Long Pants 1: 02', ''),
            (0x0187, 'Long Pants 1: 03', ''),
            (0x0207, 'Long Pants 1: 04', ''),
            (0x0287, 'Long Pants 1: 05', ''),
            (0x0307, 'Long Pants 1: 06', ''),
            (0x0387, 'Long Pants 1: 07', ''),
            (0x0407, 'Long Pants 1: 08', ''),
            (0x0487, 'Long Pants 1: 09', ''),
            (0x0507, 'Long Pants 1: 10', ''),
            (0x0587, 'Long Pants 1: 11', ''),
            (0x0607, 'Long Pants 1: 12', ''),
            (0x0687, 'Long Pants 1: 13', ''),
            (0x0707, 'Long Pants 1: 14', 'b108 Long Pants 1: 14'),
        ]),
        ('Long Pants 2', [
            (0x0089, 'Long Pants 2: 01', ''),
            (0x0209, 'Long Pants 2: 02', ''),
            (0x0289, 'Long Pants 2: 03', ''),
            (0x0309, 'Long Pants 2: 04', ''),
            (0x0389, 'Long Pants 2: 05', ''),
            (0x0409, 'Long Pants 2: 06', ''),
            (0x0489, 'Long Pants 2: 07', ''),
            (0x0509, 'Long Pants 2: 08', ''),
            (0x0589, 'Long Pants 2: 09', ''),
            (0x0609, 'Long Pants 2: 10', ''),
            (0x0689, 'Long Pants 2: 11', ''),
            (0x0709, 'Long Pants 2: 12', 'b109 Long Pants 2: 12'),
        ]),
    ]),
}
ANIMAL_COSTUME = (57, [(0x0000, 'None', ''), (0x0083, 'Bear', 'b100 Animal Costume'), (0x0103, 'Panda', 'b100 Animal Costume'), (0x0183, 'Tiger', 'b100 Animal Costume')])
F_UPPER_BASE = 0x08   # upper costume base (0 = None, 1-3) - the game writes it next to the part field
F_LOWER_BASE = 0x09   # Full Pants base (0 = None, 1-4) - same idea for type 55 (Long Pants 1 -> 3, 2 -> 4)
TRUNKS_NONE = 0x0083  # trunks base None = folder 1 item 1 whatever the body type (seen on types 2 and 4)
COSTUME_TYPES = {54, 55}   # upper costume + Full Pants (57, the animal costume, is handled on its own)

UPPER_LISTS = {   # part type -> menu list in menu order: (save id, name, unlock card or '', blocks parts) - from caw_parts.csv
    0: [(0x0003, 'None', '', False), (0x0085, 'Full Body: Plain', '', False), (0x0105, 'Full Body: Stripes 01', '', False), (0x0185, 'Full Body: Stripes 02', '', False), (0x0205, 'Full Body: Stripes 03', '', False), (0x0285, 'Full Body: Stripes 04', '', False), (0x0305, 'Full Body: Stripes 05', '', False), (0x0385, 'Full Body: Stripes 06', '', False), (0x0405, 'Full Body: Checkered 01', '', False), (0x0485, 'Full Body: Checkered 02', '', False), (0x0505, 'Full Body: Plaid 01', '', False), (0x0585, 'Full Body: Plaid 02', '', False), (0x0605, 'Full Body: Camouflage', '', False), (0x0685, 'Full Body: Leopard Print', '', False), (0x0705, 'Full Body: Tiger Print', '', False), (0x0785, 'Full Body: Zebra Print', '', False), (0x0805, 'Full Body: Crocodile Print', '', False), (0x0885, 'Full Body: Snake Print', '', False), (0x0905, 'Full Body: Polka Dot', '', False), (0x0985, 'Full Body: Arabesque', '', False), (0x0C05, 'Full Body: Flower', '', False), (0x0A05, 'Full Body: Grotesque', '', False), (0x0A85, 'Full Body: Gauze', '', False), (0x0C85, 'Full Body: Mesh', '', False), (0x0B05, 'Full Body: Bones', '', False), (0x0B85, 'Full Body: Metallic', '', True), (0x0087, 'T-Shirt: Plain', '', False), (0x0107, 'T-Shirt: Stripes 01', '', False), (0x0187, 'T-Shirt: Stripes 02', '', False), (0x0207, 'T-Shirt: Stripes 03', '', False), (0x0287, 'T-Shirt: Stripes 04', '', False), (0x0307, 'T-Shirt: Stripes 05', '', False), (0x0387, 'T-Shirt: Stripes 06', '', False), (0x0407, 'T-Shirt: Checkered 01', '', False), (0x0487, 'T-Shirt: Checkered 02', '', False), (0x0507, 'T-Shirt: Plaid 01', '', False), (0x0587, 'T-Shirt: Plaid 02', '', False), (0x0607, 'T-Shirt: Camouflage', '', False), (0x0687, 'T-Shirt: Leopard Print', '', False), (0x0707, 'T-Shirt: Tiger Print', '', False), (0x0787, 'T-Shirt: Zebra Print', '', False), (0x0807, 'T-Shirt: Crocodile Print', '', False), (0x0887, 'T-Shirt: Snake Print', '', False), (0x0907, 'T-Shirt: Polka Dot', '', False), (0x0987, 'T-Shirt: Arabesque', '', False), (0x0C07, 'T-Shirt: Flower', '', False), (0x0089, 'Baby T: Plain', '', False), (0x0109, 'Baby T: Stripes 01', '', False), (0x0189, 'Baby T: Stripes 02', '', False), (0x0209, 'Baby T: Stripes 03', '', False), (0x0289, 'Baby T: Stripes 04', '', False), (0x0309, 'Baby T: Stripes 05', '', False), (0x0389, 'Baby T: Stripes 06', '', False), (0x0409, 'Baby T: Checkered 01', '', False), (0x0489, 'Baby T: Checkered 02', '', False), (0x0509, 'Baby T: Plaid 01', '', False), (0x0589, 'Baby T: Plaid 02', '', False), (0x0609, 'Baby T: Camouflage', '', False), (0x0689, 'Baby T: Leopard Print', '', False), (0x0709, 'Baby T: Tiger Print', '', False), (0x0789, 'Baby T: Zebra Print', '', False), (0x0809, 'Baby T: Crocodile Print', '', False), (0x0889, 'Baby T: Snake Print', '', False), (0x0909, 'Baby T: Polka Dot', '', False), (0x0989, 'Baby T: Arabesque', '', False), (0x0C09, 'Baby T: Flower', '', False), (0x008B, 'Shirt: Plain', '', False), (0x010B, 'Shirt: Stripes 01', '', False), (0x018B, 'Shirt: Stripes 02', '', False), (0x020B, 'Shirt: Stripes 03', '', False), (0x028B, 'Shirt: Stripes 04', '', False), (0x030B, 'Shirt: Stripes 05', '', False), (0x038B, 'Shirt: Stripes 06', '', False), (0x040B, 'Shirt: Checkered 01', '', False), (0x048B, 'Shirt: Checkered 02', '', False), (0x050B, 'Shirt: Plaid 01', '', False), (0x058B, 'Shirt: Plaid 02', '', False), (0x060B, 'Shirt: Camouflage', '', False), (0x068B, 'Shirt: Leopard Print', '', False), (0x070B, 'Shirt: Tiger Print', '', False), (0x078B, 'Shirt: Zebra Print', '', False), (0x080B, 'Shirt: Crocodile Print', '', False), (0x088B, 'Shirt: Snake Print', '', False), (0x090B, 'Shirt: Polka Dot', '', False), (0x098B, 'Shirt: Arabesque', '', False), (0x0C0B, 'Shirt: Flower', '', False), (0x008D, 'Tank Top: Plain', '', False), (0x010D, 'Tank Top: Stripes 01', '', False), (0x018D, 'Tank Top: Stripes 02', '', False), (0x020D, 'Tank Top: Stripes 03', '', False), (0x028D, 'Tank Top: Stripes 04', '', False), (0x030D, 'Tank Top: Stripes 05', '', False), (0x038D, 'Tank Top: Stripes 06', '', False), (0x040D, 'Tank Top: Checkered 01', '', False), (0x048D, 'Tank Top: Checkered 02', '', False), (0x050D, 'Tank Top: Plaid 01', '', False), (0x058D, 'Tank Top: Plaid 02', '', False), (0x060D, 'Tank Top: Camouflage', '', False), (0x068D, 'Tank Top: Leopard Print', '', False), (0x070D, 'Tank Top: Tiger Print', '', False), (0x078D, 'Tank Top: Zebra Print', '', False), (0x080D, 'Tank Top: Crocodile Print', '', False), (0x088D, 'Tank Top: Snake Print', '', False), (0x090D, 'Tank Top: Polka Dot', '', False), (0x098D, 'Tank Top: Arabesque', '', False), (0x0C0D, 'Tank Top: Flower', '', False), (0x008F, 'Singlet: Plain', '', False), (0x010F, 'Singlet: Stripes 01', '', False), (0x018F, 'Singlet: Stripes 02', '', False), (0x020F, 'Singlet: Stripes 03', '', False), (0x028F, 'Singlet: Stripes 04', '', False), (0x030F, 'Singlet: Stripes 05', '', False), (0x038F, 'Singlet: Stripes 06', '', False), (0x040F, 'Singlet: Checkered 01', '', False), (0x048F, 'Singlet: Checkered 02', '', False), (0x050F, 'Singlet: Plaid 01', '', False), (0x058F, 'Singlet: Plaid 02', '', False), (0x060F, 'Singlet: Camouflage', '', False), (0x068F, 'Singlet: Leopard Print', '', False), (0x070F, 'Singlet: Tiger Print', '', False), (0x078F, 'Singlet: Zebra Print', '', False), (0x080F, 'Singlet: Crocodile Print', '', False), (0x088F, 'Singlet: Snake Print', '', False), (0x090F, 'Singlet: Polka Dot', '', False), (0x098F, 'Singlet: Arabesque', '', False), (0x0C0F, 'Singlet: Flower', '', False), (0x0091, 'Vest: Plain', '', False), (0x0111, 'Vest: Stripes 01', '', False), (0x0191, 'Vest: Stripes 02', '', False), (0x0211, 'Vest: Stripes 03', '', False), (0x0291, 'Vest: Stripes 04', '', False), (0x0311, 'Vest: Stripes 05', '', False), (0x0391, 'Vest: Stripes 06', '', False), (0x0411, 'Vest: Checkered 01', '', False), (0x0491, 'Vest: Checkered 02', '', False), (0x0511, 'Vest: Plaid 01', '', False), (0x0591, 'Vest: Plaid 02', '', False), (0x0611, 'Vest: Camouflage', '', False), (0x0691, 'Vest: Leopard Print', '', False), (0x0711, 'Vest: Tiger Print', '', False), (0x0791, 'Vest: Zebra Print', '', False), (0x0811, 'Vest: Crocodile Print', '', False), (0x0891, 'Vest: Snake Print', '', False), (0x0911, 'Vest: Polka Dot', '', False), (0x0991, 'Vest: Arabesque', '', False), (0x0C11, 'Vest: Flower', '', False), (0x0093, 'One-Shoulder Singlet: Plain', 'b104 One-Shoulder Singlet', False), (0x0113, 'One-Shoulder Singlet: Stripes 01', 'b104 One-Shoulder Singlet', False), (0x0193, 'One-Shoulder Singlet: Stripes 02', 'b104 One-Shoulder Singlet', False), (0x0213, 'One-Shoulder Singlet: Stripes 03', 'b104 One-Shoulder Singlet', False), (0x0293, 'One-Shoulder Singlet: Stripes 04', 'b104 One-Shoulder Singlet', False), (0x0313, 'One-Shoulder Singlet: Stripes 05', 'b104 One-Shoulder Singlet', False), (0x0393, 'One-Shoulder Singlet: Stripes 06', 'b104 One-Shoulder Singlet', False), (0x0413, 'One-Shoulder Singlet: Checkered 01', 'b104 One-Shoulder Singlet', False), (0x0493, 'One-Shoulder Singlet: Checkered 02', 'b104 One-Shoulder Singlet', False), (0x0513, 'One-Shoulder Singlet: Plaid 01', 'b104 One-Shoulder Singlet', False), (0x0593, 'One-Shoulder Singlet: Plaid 02', 'b104 One-Shoulder Singlet', False), (0x0613, 'One-Shoulder Singlet: Camouflage', 'b104 One-Shoulder Singlet', False), (0x0693, 'One-Shoulder Singlet: Leopard Print', 'b104 One-Shoulder Singlet', False), (0x0713, 'One-Shoulder Singlet: Tiger Print', 'b104 One-Shoulder Singlet', False), (0x0793, 'One-Shoulder Singlet: Zebra Print', 'b104 One-Shoulder Singlet', False), (0x0813, 'One-Shoulder Singlet: Crocodile Print', 'b104 One-Shoulder Singlet', False), (0x0893, 'One-Shoulder Singlet: Snake Print', 'b104 One-Shoulder Singlet', False), (0x0913, 'One-Shoulder Singlet: Polka Dot', 'b104 One-Shoulder Singlet', False), (0x0993, 'One-Shoulder Singlet: Arabesque', 'b104 One-Shoulder Singlet', False), (0x0C13, 'One-Shoulder Singlet: Flower', 'b104 One-Shoulder Singlet', False)],
    1: [(0x0000, 'None', '', False), (0x008B, 'Accessory 01', '', False), (0x010B, 'Accessory 02', '', False), (0x018B, 'Accessory 03', '', False), (0x050B, 'Accessory 04', '', False), (0x020B, 'Accessory 05', '', False), (0x028B, 'Accessory 06', '', False), (0x030B, 'Accessory 07', '', False), (0x038B, 'Accessory 08', '', False), (0x040B, 'Accessory 09', '', False), (0x048B, 'Accessory 10', '', False), (0x058B, 'Accessory 11', '', False), (0x060B, 'Accessory 12', 'b107 Accessory 12', False), (0x080B, 'Accessory 13', '', False), (0x068B, 'Accessory 14', '', False), (0x070B, 'Accessory 15', '', False), (0x078B, 'Accessory 16', '', False), (0x0087, 'Front Body Paint 01', '', False), (0x0107, 'Front Body Paint 02', '', False), (0x0187, 'Front Body Paint 03', '', False), (0x0207, 'Front Body Paint 04', '', False), (0x0287, 'Front Body Paint 05', '', False), (0x0307, 'Front Body Paint 06', '', False), (0x0387, 'Front Body Paint 07', '', False), (0x0407, 'Front Body Paint 08', '', False), (0x0487, 'Front Body Paint 09', '', False), (0x0507, 'Front Body Paint 10', '', False), (0x0587, 'Front Body Paint 11', '', False), (0x0687, 'Front Body Paint 12', '', False), (0x0707, 'Front Body Paint 13', '', False), (0x0787, 'Front Body Paint 14', '', False), (0x0607, 'Front Body Paint 15', '', False), (0x0807, 'Front Body Paint 16', 'b105 Front Body Paint 16', False), (0x1987, 'Front Body Logo 01', '', False), (0x1A07, 'Front Body Logo 02', '', False), (0x1A87, 'Front Body Logo 03', '', False), (0x1B87, 'Front Body Logo 04', '', False), (0x1C07, 'Front Body Logo 05', '', False), (0x1B07, 'Front Body Logo 06', '', False), (0x2187, 'Front Body Logo 07', '', False), (0x1C87, 'Front Body Logo 08', '', False), (0x1D07, 'Front Body Logo 09', '', False), (0x1D87, 'Front Body Logo 10', '', False), (0x1E07, 'Front Body Logo 11', '', False), (0x1E87, 'Front Body Logo 12', '', False), (0x1F07, 'Front Body Logo 13', '', False), (0x1F87, 'Front Body Logo 14', '', False), (0x2007, 'Front Body Logo 15', '', False), (0x2107, 'Front Body Logo 16', '', False), (0x2087, 'Front Body Logo 17', '', False), (0x0089, 'Back Body Paint 01', '', False), (0x0109, 'Back Body Paint 02', '', False), (0x0189, 'Back Body Paint 03', '', False), (0x0209, 'Back Body Paint 04', '', False), (0x0289, 'Back Body Paint 05', '', False), (0x0309, 'Back Body Paint 06', '', False), (0x0389, 'Back Body Paint 07', '', False), (0x0409, 'Back Body Paint 08', '', False), (0x0489, 'Back Body Paint 09', '', False), (0x0509, 'Back Body Paint 10', '', False), (0x0589, 'Back Body Paint 11', '', False), (0x0689, 'Back Body Paint 12', '', False), (0x0889, 'Back Body Paint 13', 'b106 Back Body Paint 13, 14, and 15', False), (0x0909, 'Back Body Paint 14', 'b106 Back Body Paint 13, 14, and 15', False), (0x0989, 'Back Body Paint 15', 'b106 Back Body Paint 13, 14, and 15', False), (0x1989, 'Back Body Logo 01', '', False), (0x1A09, 'Back Body Logo 02', '', False), (0x1A89, 'Back Body Logo 03', '', False), (0x1B89, 'Back Body Logo 04', '', False), (0x1C09, 'Back Body Logo 05', '', False), (0x1B09, 'Back Body Logo 06', '', False), (0x2189, 'Back Body Logo 07', '', False), (0x1C89, 'Back Body Logo 08', '', False), (0x1D09, 'Back Body Logo 09', '', False), (0x1D89, 'Back Body Logo 10', '', False), (0x1E09, 'Back Body Logo 11', '', False), (0x1E89, 'Back Body Logo 12', '', False), (0x1F09, 'Back Body Logo 13', '', False), (0x1F89, 'Back Body Logo 14', '', False), (0x2009, 'Back Body Logo 15', '', False), (0x2109, 'Back Body Logo 16', '', False), (0x2089, 'Back Body Logo 17', '', False)],
    2: [(0x0000, 'None', '', False), (0x008B, 'Accessory 01', '', False), (0x010B, 'Accessory 02', '', False), (0x018B, 'Accessory 03', '', False), (0x050B, 'Accessory 04', '', False), (0x020B, 'Accessory 05', '', False), (0x028B, 'Accessory 06', '', False), (0x030B, 'Accessory 07', '', False), (0x038B, 'Accessory 08', '', False), (0x040B, 'Accessory 09', '', False), (0x048B, 'Accessory 10', '', False), (0x058B, 'Accessory 11', '', False), (0x060B, 'Accessory 12', 'b107 Accessory 12', False), (0x080B, 'Accessory 13', '', False), (0x068B, 'Accessory 14', '', False), (0x070B, 'Accessory 15', '', False), (0x078B, 'Accessory 16', '', False), (0x0087, 'Front Body Paint 01', '', False), (0x0107, 'Front Body Paint 02', '', False), (0x0187, 'Front Body Paint 03', '', False), (0x0207, 'Front Body Paint 04', '', False), (0x0287, 'Front Body Paint 05', '', False), (0x0307, 'Front Body Paint 06', '', False), (0x0387, 'Front Body Paint 07', '', False), (0x0407, 'Front Body Paint 08', '', False), (0x0487, 'Front Body Paint 09', '', False), (0x0507, 'Front Body Paint 10', '', False), (0x0587, 'Front Body Paint 11', '', False), (0x0687, 'Front Body Paint 12', '', False), (0x0707, 'Front Body Paint 13', '', False), (0x0787, 'Front Body Paint 14', '', False), (0x0607, 'Front Body Paint 15', '', False), (0x0807, 'Front Body Paint 16', 'b105 Front Body Paint 16', False), (0x1987, 'Front Body Logo 01', '', False), (0x1A07, 'Front Body Logo 02', '', False), (0x1A87, 'Front Body Logo 03', '', False), (0x1B87, 'Front Body Logo 04', '', False), (0x1C07, 'Front Body Logo 05', '', False), (0x1B07, 'Front Body Logo 06', '', False), (0x2187, 'Front Body Logo 07', '', False), (0x1C87, 'Front Body Logo 08', '', False), (0x1D07, 'Front Body Logo 09', '', False), (0x1D87, 'Front Body Logo 10', '', False), (0x1E07, 'Front Body Logo 11', '', False), (0x1E87, 'Front Body Logo 12', '', False), (0x1F07, 'Front Body Logo 13', '', False), (0x1F87, 'Front Body Logo 14', '', False), (0x2007, 'Front Body Logo 15', '', False), (0x2107, 'Front Body Logo 16', '', False), (0x2087, 'Front Body Logo 17', '', False), (0x0089, 'Back Body Paint 01', '', False), (0x0109, 'Back Body Paint 02', '', False), (0x0189, 'Back Body Paint 03', '', False), (0x0209, 'Back Body Paint 04', '', False), (0x0289, 'Back Body Paint 05', '', False), (0x0309, 'Back Body Paint 06', '', False), (0x0389, 'Back Body Paint 07', '', False), (0x0409, 'Back Body Paint 08', '', False), (0x0489, 'Back Body Paint 09', '', False), (0x0509, 'Back Body Paint 10', '', False), (0x0589, 'Back Body Paint 11', '', False), (0x0689, 'Back Body Paint 12', '', False), (0x0889, 'Back Body Paint 13', 'b106 Back Body Paint 13, 14, and 15', False), (0x0909, 'Back Body Paint 14', 'b106 Back Body Paint 13, 14, and 15', False), (0x0989, 'Back Body Paint 15', 'b106 Back Body Paint 13, 14, and 15', False), (0x1989, 'Back Body Logo 01', '', False), (0x1A09, 'Back Body Logo 02', '', False), (0x1A89, 'Back Body Logo 03', '', False), (0x1B89, 'Back Body Logo 04', '', False), (0x1C09, 'Back Body Logo 05', '', False), (0x1B09, 'Back Body Logo 06', '', False), (0x2189, 'Back Body Logo 07', '', False), (0x1C89, 'Back Body Logo 08', '', False), (0x1D09, 'Back Body Logo 09', '', False), (0x1D89, 'Back Body Logo 10', '', False), (0x1E09, 'Back Body Logo 11', '', False), (0x1E89, 'Back Body Logo 12', '', False), (0x1F09, 'Back Body Logo 13', '', False), (0x1F89, 'Back Body Logo 14', '', False), (0x2009, 'Back Body Logo 15', '', False), (0x2109, 'Back Body Logo 16', '', False), (0x2089, 'Back Body Logo 17', '', False)],
    3: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    4: [(0x0000, 'None', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False), (0x0707, 'Body Paint 13', '', False)],
    5: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    6: [(0x0000, 'None', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False), (0x0707, 'Body Paint 13', '', False)],
    7: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    8: [(0x0000, 'None', '', False), (0x008D, 'Elbow pad 01', '', False), (0x010D, 'Elbow pad 02', '', False), (0x018D, 'Elbow pad 03', '', False), (0x020D, 'Elbow pad 04', '', False), (0x028D, 'Elbow pad 05', '', False), (0x030D, 'Elbow pad 06', '', False), (0x038D, 'Elbow pad 07', '', False), (0x040D, 'Elbow pad 08', '', False), (0x048D, 'Elbow pad 09', '', False), (0x050D, 'Elbow pad 10', '', False), (0x058D, 'Elbow pad 11', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    9: [(0x0000, 'None', '', False), (0x008D, 'Elbow pad 01', '', False), (0x010D, 'Elbow pad 02', '', False), (0x018D, 'Elbow pad 03', '', False), (0x020D, 'Elbow pad 04', '', False), (0x028D, 'Elbow pad 05', '', False), (0x030D, 'Elbow pad 06', '', False), (0x038D, 'Elbow pad 07', '', False), (0x040D, 'Elbow pad 08', '', False), (0x048D, 'Elbow pad 09', '', False), (0x050D, 'Elbow pad 10', '', False), (0x058D, 'Elbow pad 11', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    10: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    11: [(0x0000, 'None', '', False), (0x008D, 'Elbow pad 01', '', False), (0x010D, 'Elbow pad 02', '', False), (0x018D, 'Elbow pad 03', '', False), (0x020D, 'Elbow pad 04', '', False), (0x028D, 'Elbow pad 05', '', False), (0x030D, 'Elbow pad 06', '', False), (0x038D, 'Elbow pad 07', '', False), (0x040D, 'Elbow pad 08', '', False), (0x048D, 'Elbow pad 09', '', False), (0x050D, 'Elbow pad 10', '', False), (0x058D, 'Elbow pad 11', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    12: [(0x0000, 'None', '', False), (0x008D, 'Elbow pad 01', '', False), (0x010D, 'Elbow pad 02', '', False), (0x018D, 'Elbow pad 03', '', False), (0x020D, 'Elbow pad 04', '', False), (0x028D, 'Elbow pad 05', '', False), (0x030D, 'Elbow pad 06', '', False), (0x038D, 'Elbow pad 07', '', False), (0x040D, 'Elbow pad 08', '', False), (0x048D, 'Elbow pad 09', '', False), (0x050D, 'Elbow pad 10', '', False), (0x058D, 'Elbow pad 11', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    13: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    14: [(0x0000, 'None', '', False), (0x008F, 'Wristband 01', '', False), (0x010F, 'Wristband 02', '', False), (0x018F, 'Wristband 03', '', False), (0x020F, 'Wristband 04', '', False), (0x028F, 'Wristband 05', '', False), (0x030F, 'Wristband 06', '', False), (0x038F, 'Wristband 07', '', False), (0x040F, 'Wristband 08', '', False), (0x048F, 'Wristband 09', '', False), (0x050F, 'Wristband 10', '', False), (0x058F, 'Wristband 11', '', False), (0x060F, 'Wristband 12', '', False), (0x068F, 'Wristband 13', '', False), (0x070F, 'Wristband 14', '', False), (0x078F, 'Wristband 15', '', False), (0x080F, 'Wristband 16', '', False), (0x088F, 'Wristband 17', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    15: [(0x0000, 'None', '', False), (0x008F, 'Wristband 01', '', False), (0x010F, 'Wristband 02', '', False), (0x018F, 'Wristband 03', '', False), (0x020F, 'Wristband 04', '', False), (0x028F, 'Wristband 05', '', False), (0x030F, 'Wristband 06', '', False), (0x038F, 'Wristband 07', '', False), (0x040F, 'Wristband 08', '', False), (0x048F, 'Wristband 09', '', False), (0x050F, 'Wristband 10', '', False), (0x058F, 'Wristband 11', '', False), (0x060F, 'Wristband 12', '', False), (0x068F, 'Wristband 13', '', False), (0x070F, 'Wristband 14', '', False), (0x078F, 'Wristband 15', '', False), (0x080F, 'Wristband 16', '', False), (0x088F, 'Wristband 17', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    16: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    17: [(0x0000, 'None', '', False), (0x008F, 'Wristband 01', '', False), (0x010F, 'Wristband 02', '', False), (0x018F, 'Wristband 03', '', False), (0x020F, 'Wristband 04', '', False), (0x028F, 'Wristband 05', '', False), (0x030F, 'Wristband 06', '', False), (0x038F, 'Wristband 07', '', False), (0x040F, 'Wristband 08', '', False), (0x048F, 'Wristband 09', '', False), (0x050F, 'Wristband 10', '', False), (0x058F, 'Wristband 11', '', False), (0x060F, 'Wristband 12', '', False), (0x068F, 'Wristband 13', '', False), (0x070F, 'Wristband 14', '', False), (0x078F, 'Wristband 15', '', False), (0x080F, 'Wristband 16', '', False), (0x088F, 'Wristband 17', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    18: [(0x0000, 'None', '', False), (0x008F, 'Wristband 01', '', False), (0x010F, 'Wristband 02', '', False), (0x018F, 'Wristband 03', '', False), (0x020F, 'Wristband 04', '', False), (0x028F, 'Wristband 05', '', False), (0x030F, 'Wristband 06', '', False), (0x038F, 'Wristband 07', '', False), (0x040F, 'Wristband 08', '', False), (0x048F, 'Wristband 09', '', False), (0x050F, 'Wristband 10', '', False), (0x058F, 'Wristband 11', '', False), (0x060F, 'Wristband 12', '', False), (0x068F, 'Wristband 13', '', False), (0x070F, 'Wristband 14', '', False), (0x078F, 'Wristband 15', '', False), (0x080F, 'Wristband 16', '', False), (0x088F, 'Wristband 17', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    19: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    20: [(0x0000, 'None', '', False), (0x0091, 'Gloves 01', '', False), (0x0111, 'Gloves 02', '', False), (0x0191, 'Gloves 03', '', False), (0x0211, 'Gloves 04', '', False), (0x0291, 'Gloves 05', '', False), (0x0311, 'Gloves 06', '', False), (0x0391, 'Gloves 07', '', False), (0x0411, 'Gloves 08', '', False), (0x0491, 'Gloves 09', '', False), (0x0511, 'Gloves 10', '', False), (0x0591, 'Gloves 11', '', False), (0x0611, 'Gloves 12', '', False), (0x0691, 'Gloves 13', '', False)],
    21: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    22: [(0x0000, 'None', '', False), (0x0091, 'Gloves 01', '', False), (0x0111, 'Gloves 02', '', False), (0x0191, 'Gloves 03', '', False), (0x0211, 'Gloves 04', '', False), (0x0291, 'Gloves 05', '', False), (0x0311, 'Gloves 06', '', False), (0x0391, 'Gloves 07', '', False), (0x0411, 'Gloves 08', '', False), (0x0491, 'Gloves 09', '', False), (0x0511, 'Gloves 10', '', False), (0x0591, 'Gloves 11', '', False), (0x0611, 'Gloves 12', '', False), (0x0691, 'Gloves 13', '', False)],
}
LOWER_LISTS = {   # part type -> menu list in menu order (same layout as UPPER_LISTS) - from caw_parts.csv
    23: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    24: [(0x0000, 'None', '', False), (0x0093, 'Belt 01', '', False), (0x0113, 'Belt 02', '', False), (0x0193, 'Belt 03', '', False), (0x0213, 'Belt 04', '', False), (0x0293, 'Belt 05', '', False), (0x0313, 'Belt 06', '', False), (0x0393, 'Belt 07', '', False), (0x0413, 'Belt 08', '', False), (0x0493, 'Belt 09', '', False), (0x0513, 'Belt 10', '', False), (0x0593, 'Belt 11', '', False), (0x0613, 'Belt 12', '', False), (0x0693, 'Belt 13', '', False), (0x0713, 'Belt 14', '', False), (0x0087, 'Front Body Paint 01', '', False), (0x0107, 'Front Body Paint 02', '', False), (0x0187, 'Front Body Paint 03', '', False), (0x0207, 'Front Body Paint 04', '', False), (0x0287, 'Front Body Paint 05', '', False), (0x0307, 'Front Body Paint 06', '', False), (0x0387, 'Front Body Paint 07', '', False), (0x0407, 'Front Body Paint 08', '', False), (0x0487, 'Front Body Paint 09', '', False), (0x0507, 'Front Body Paint 10', '', False), (0x0587, 'Front Body Paint 11', '', False), (0x0687, 'Front Body Paint 12', '', False), (0x0089, 'Back Body Paint 01', '', False), (0x0109, 'Back Body Paint 02', '', False), (0x0189, 'Back Body Paint 03', '', False), (0x0209, 'Back Body Paint 04', '', False), (0x0289, 'Back Body Paint 05', '', False), (0x0309, 'Back Body Paint 06', '', False), (0x0389, 'Back Body Paint 07', '', False), (0x0409, 'Back Body Paint 08', '', False), (0x0489, 'Back Body Paint 09', '', False), (0x0509, 'Back Body Paint 10', '', False), (0x0589, 'Back Body Paint 11', '', False), (0x0689, 'Back Body Paint 12', '', False), (0x1989, 'Back Body Logo 01', '', False), (0x1A09, 'Back Body Logo 02', '', False), (0x1A89, 'Back Body Logo 03', '', False), (0x1B89, 'Back Body Logo 04', '', False), (0x1C09, 'Back Body Logo 05', '', False), (0x1B09, 'Back Body Logo 06', '', False), (0x2189, 'Back Body Logo 07', '', False), (0x1C89, 'Back Body Logo 08', '', False), (0x1D09, 'Back Body Logo 09', '', False), (0x1D89, 'Back Body Logo 10', '', False), (0x1E09, 'Back Body Logo 11', '', False), (0x1E89, 'Back Body Logo 12', '', False), (0x1F09, 'Back Body Logo 13', '', False), (0x1F89, 'Back Body Logo 14', '', False), (0x2009, 'Back Body Logo 15', '', False), (0x2109, 'Back Body Logo 16', '', False), (0x2089, 'Back Body Logo 17', '', False)],
    25: [(0x0000, 'None', '', False), (0x0093, 'Belt 01', '', False), (0x0113, 'Belt 02', '', False), (0x0193, 'Belt 03', '', False), (0x0213, 'Belt 04', '', False), (0x0293, 'Belt 05', '', False), (0x0313, 'Belt 06', '', False), (0x0393, 'Belt 07', '', False), (0x0413, 'Belt 08', '', False), (0x0493, 'Belt 09', '', False), (0x0513, 'Belt 10', '', False), (0x0593, 'Belt 11', '', False), (0x0613, 'Belt 12', '', False), (0x0693, 'Belt 13', '', False), (0x0713, 'Belt 14', '', False), (0x0087, 'Front Body Paint 01', '', False), (0x0107, 'Front Body Paint 02', '', False), (0x0187, 'Front Body Paint 03', '', False), (0x0207, 'Front Body Paint 04', '', False), (0x0287, 'Front Body Paint 05', '', False), (0x0307, 'Front Body Paint 06', '', False), (0x0387, 'Front Body Paint 07', '', False), (0x0407, 'Front Body Paint 08', '', False), (0x0487, 'Front Body Paint 09', '', False), (0x0507, 'Front Body Paint 10', '', False), (0x0587, 'Front Body Paint 11', '', False), (0x0687, 'Front Body Paint 12', '', False), (0x0089, 'Back Body Paint 01', '', False), (0x0109, 'Back Body Paint 02', '', False), (0x0189, 'Back Body Paint 03', '', False), (0x0209, 'Back Body Paint 04', '', False), (0x0289, 'Back Body Paint 05', '', False), (0x0309, 'Back Body Paint 06', '', False), (0x0389, 'Back Body Paint 07', '', False), (0x0409, 'Back Body Paint 08', '', False), (0x0489, 'Back Body Paint 09', '', False), (0x0509, 'Back Body Paint 10', '', False), (0x0589, 'Back Body Paint 11', '', False), (0x0689, 'Back Body Paint 12', '', False), (0x1989, 'Back Body Logo 01', '', False), (0x1A09, 'Back Body Logo 02', '', False), (0x1A89, 'Back Body Logo 03', '', False), (0x1B89, 'Back Body Logo 04', '', False), (0x1C09, 'Back Body Logo 05', '', False), (0x1B09, 'Back Body Logo 06', '', False), (0x2189, 'Back Body Logo 07', '', False), (0x1C89, 'Back Body Logo 08', '', False), (0x1D09, 'Back Body Logo 09', '', False), (0x1D89, 'Back Body Logo 10', '', False), (0x1E09, 'Back Body Logo 11', '', False), (0x1E89, 'Back Body Logo 12', '', False), (0x1F09, 'Back Body Logo 13', '', False), (0x1F89, 'Back Body Logo 14', '', False), (0x2009, 'Back Body Logo 15', '', False), (0x2109, 'Back Body Logo 16', '', False), (0x2089, 'Back Body Logo 17', '', False)],
    26: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    27: [(0x0000, 'None', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    28: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    29: [(0x0000, 'None', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    30: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    31: [(0x0000, 'None', '', False), (0x0095, 'Knee Pad 01', '', False), (0x0115, 'Knee Pad 02', '', False), (0x0195, 'Knee Pad 03', '', False), (0x0215, 'Knee Pad 04', '', False), (0x0295, 'Knee Pad 05', '', False), (0x0315, 'Knee Pad 06', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    32: [(0x0000, 'None', '', False), (0x0095, 'Knee Pad 01', '', False), (0x0115, 'Knee Pad 02', '', False), (0x0195, 'Knee Pad 03', '', False), (0x0215, 'Knee Pad 04', '', False), (0x0295, 'Knee Pad 05', '', False), (0x0315, 'Knee Pad 06', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    33: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    34: [(0x0000, 'None', '', False), (0x0095, 'Knee Pad 01', '', False), (0x0115, 'Knee Pad 02', '', False), (0x0195, 'Knee Pad 03', '', False), (0x0215, 'Knee Pad 04', '', False), (0x0295, 'Knee Pad 05', '', False), (0x0315, 'Knee Pad 06', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    35: [(0x0000, 'None', '', False), (0x0095, 'Knee Pad 01', '', False), (0x0115, 'Knee Pad 02', '', False), (0x0195, 'Knee Pad 03', '', False), (0x0215, 'Knee Pad 04', '', False), (0x0295, 'Knee Pad 05', '', False), (0x0315, 'Knee Pad 06', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    36: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    37: [(0x0000, 'None', '', False), (0x0097, 'Boots 01', '', False), (0x0117, 'Boots 02', '', False), (0x0197, 'Boots 03', '', False), (0x0217, 'Boots 04', '', False), (0x0297, 'Boots 05', '', False), (0x0317, 'Boots 06', '', False), (0x0397, 'Boots 07', '', False), (0x0417, 'Boots 08', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    38: [(0x0000, 'None', '', False), (0x0097, 'Boots 01', '', False), (0x0117, 'Boots 02', '', False), (0x0197, 'Boots 03', '', False), (0x0217, 'Boots 04', '', False), (0x0297, 'Boots 05', '', False), (0x0317, 'Boots 06', '', False), (0x0397, 'Boots 07', '', False), (0x0417, 'Boots 08', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    39: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    40: [(0x0000, 'None', '', False), (0x0097, 'Boots 01', '', False), (0x0117, 'Boots 02', '', False), (0x0197, 'Boots 03', '', False), (0x0217, 'Boots 04', '', False), (0x0297, 'Boots 05', '', False), (0x0317, 'Boots 06', '', False), (0x0397, 'Boots 07', '', False), (0x0417, 'Boots 08', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    41: [(0x0000, 'None', '', False), (0x0097, 'Boots 01', '', False), (0x0117, 'Boots 02', '', False), (0x0197, 'Boots 03', '', False), (0x0217, 'Boots 04', '', False), (0x0297, 'Boots 05', '', False), (0x0317, 'Boots 06', '', False), (0x0397, 'Boots 07', '', False), (0x0417, 'Boots 08', '', False), (0x0087, 'Body Paint 01', '', False), (0x0107, 'Body Paint 02', '', False), (0x0187, 'Body Paint 03', '', False), (0x0207, 'Body Paint 04', '', False), (0x0287, 'Body Paint 05', '', False), (0x0307, 'Body Paint 06', '', False), (0x0387, 'Body Paint 07', '', False), (0x0407, 'Body Paint 08', '', False), (0x0487, 'Body Paint 09', '', False), (0x0507, 'Body Paint 10', '', False), (0x0587, 'Body Paint 11', '', False), (0x0687, 'Body Paint 12', '', False)],
    42: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    43: [(0x0000, 'None', '', False), (0x0097, 'Boots 01', '', False), (0x0117, 'Boots 02', '', False), (0x0197, 'Boots 03', '', False), (0x0217, 'Boots 04', '', False), (0x0297, 'Boots 05', '', False), (0x0317, 'Boots 06', '', False), (0x0397, 'Boots 07', '', False), (0x0417, 'Boots 08', '', False), (0x0497, 'Boots 09', '', False), (0x0617, 'Boots 10', '', False), (0x0517, 'Boots 11', '', False), (0x0597, 'Boots 12', '', False)],
    44: [(0x0003, 'None', '', False), (0x0085, 'Plain', '', False), (0x0105, 'Stripes 01', '', False), (0x0185, 'Stripes 02', '', False), (0x0205, 'Stripes 03', '', False), (0x0285, 'Stripes 04', '', False), (0x0305, 'Stripes 05', '', False), (0x0385, 'Stripes 06', '', False), (0x0405, 'Checkered 01', '', False), (0x0485, 'Checkered 02', '', False), (0x0505, 'Plaid 01', '', False), (0x0585, 'Plaid 02', '', False), (0x0605, 'Camouflage', '', False), (0x0685, 'Leopard Print', '', False), (0x0705, 'Tiger Print', '', False), (0x0785, 'Zebra Print', '', False), (0x0805, 'Crocodile Print', '', False), (0x0885, 'Snake Print', '', False), (0x0905, 'Polka Dot', '', False), (0x0985, 'Arabesque', '', False), (0x0C05, 'Flower', '', False), (0x0A05, 'Grotesque', '', False), (0x0A85, 'Gauze', '', False), (0x0C85, 'Mesh', '', False), (0x0B05, 'Bones', '', False), (0x0B85, 'Metallic', '', True)],
    45: [(0x0000, 'None', '', False), (0x0097, 'Boots 01', '', False), (0x0117, 'Boots 02', '', False), (0x0197, 'Boots 03', '', False), (0x0217, 'Boots 04', '', False), (0x0297, 'Boots 05', '', False), (0x0317, 'Boots 06', '', False), (0x0397, 'Boots 07', '', False), (0x0417, 'Boots 08', '', False), (0x0497, 'Boots 09', '', False), (0x0617, 'Boots 10', '', False), (0x0517, 'Boots 11', '', False), (0x0597, 'Boots 12', '', False)],
}
UPPER_AREAS = {   # part type -> (area, slot); left/right as seen from the CAW's own point of view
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
UPPER_TYPES = set(UPPER_AREAS)
LOWER_AREAS = {   # part type -> (area, slot); the lower half of the Costume screen (below Full Pants)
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
LOWER_TYPES = set(LOWER_AREAS)
ATTIRE_AREAS = {**UPPER_AREAS, **LOWER_AREAS}
ATTIRE_LISTS = {**UPPER_LISTS, **LOWER_LISTS}
PAINT_FOLDERS = (3, 4)   # body paint / logos; folder 5+ = the area's own items (accessory, pad, belt, boots)
GARMENTS = ["None", "Full Body", "T-Shirt", "Baby T", "Shirt", "Tank Top", "Singlet", "Vest", "One-Shoulder Singlet"]

# The Body Type menu also rewrites these 17 base body part fields to item N (folder 1, b/01 textures).
BODY_BASE_TYPES = [0, 3, 5, 7, 10, 13, 16, 19, 21, 26, 28, 30, 33, 36, 39, 42, 44]
BODY_TYPE_ITEM = {1: 4, 2: 1, 3: 2, 4: 3, 5: 5}   # all five seen in saves (type 3 = Ryback)
BODY_TYPE_TONE = {5: {26: 1, 28: 1}, 3: {19: 3, 21: 3}}   # stored tone the game gives bare-skin pieces; 2 otherwise
item_type = lambda item: {v: k for k, v in BODY_TYPE_ITEM.items()}[item]

BRANDS = {"RAW": 0, "SD": 1, "SMACKDOWN": 1, "ECW": 2}
BRAND_NAMES = {v: k for k, v in BRANDS.items() if k != "SMACKDOWN"}


def load(path):
    """split a file into (raw save bytes, DeSmuME footer or b'')"""
    d = open(path, "rb").read()
    i = d.rfind(DSV_TAG)
    raw, foot = (d[:i], d[i:]) if i >= 0 else (d, b"")
    if raw[:32] != MAGIC:
        sys.exit("that doesn't look like an SvR 2010 save (magic missing)")
    return bytearray(raw), foot


def crc(b):
    return zlib.crc32(bytes(b)) & 0xFFFFFFFF


def fix_crcs(raw):
    # order matters: slot CRCs and the 0x24 CRC live inside the header,
    # and the header CRC at 0x20 covers them, so do that one last
    # an empty record in a fresh save has CRC 0, so only stamp records in use
    for used, crc_at, start, size in sections(raw):
        if raw[used] == 1:
            struct.pack_into("<I", raw, crc_at, crc(raw[start:start + size]))
    struct.pack_into("<I", raw, 0x24, crc(raw[0x80:0x180]))
    struct.pack_into("<I", raw, 0x20, crc(raw[0x24:0x80]))


def sections(raw):
    """(used byte, CRC offset, start, size) for every CAW record and Story record that fits in the file"""
    out = []
    for n in range(CAW_RECORDS):
        if rec_off(n) + SLOT_SIZE <= len(raw):
            out.append((0x28 + n, 0x34 + 4 * n, rec_off(n), SLOT_SIZE))
    for n in range(STORY_COUNT):
        if story_off(n) + STORY_SIZE <= len(raw):
            out.append((STORY_USED + n, STORY_CRC + 4 * n, story_off(n), STORY_SIZE))
    return out


def section_name(start):
    if start >= STORY_BASE:
        return f"story {(start - STORY_BASE) // STORY_SIZE + 1}"
    n = (start - SLOT_BASE) // SLOT_SIZE
    return (f"CAW slot {n + 1}" if n < STORY_CAW_FIRST else
            f"story {n - STORY_CAW_FIRST + 1} CAW" if n < STORY_CAW_FIRST + STORY_COUNT else f"spare record {n}")


def check(raw):
    u = lambda o: struct.unpack_from("<I", raw, o)[0]
    out = [("header 0x20", u(0x20) == crc(raw[0x24:0x80])),
           ("cards/records 0x24", u(0x24) == crc(raw[0x80:0x180]))]
    for used, crc_at, start, size in sections(raw):
        if raw[used] == 1:
            out.append((f"{section_name(start)} 0x{crc_at:X}", u(crc_at) == crc(raw[start:start + size])))
    return out


# ---------------------------------------------------------------------------
# cards and the record table (0x080 block)

def card_get(raw, cat, i):
    """(count, obtained, new) of card i (0-based, menu order) in a category"""
    cnt, n, ob, nw = CARD_CATS[cat]
    bit = lambda base: bool(raw[base + i // 8] >> (i % 8) & 1)
    return raw[cnt + i], bit(ob), bit(nw)


def card_set(raw, cat, i, count=None, obtained=None, new=None):
    cnt, n, ob, nw = CARD_CATS[cat]
    if count is not None:
        if not 0 <= count <= 255:
            sys.exit(f"{cat} {i + 1}: count has to fit in a byte (the game caps it at {CARD_MAX})")
        raw[cnt + i] = count
    for base, v in ((ob, obtained), (nw, new)):
        if v is not None:
            m = 1 << (i % 8)
            raw[base + i // 8] = (raw[base + i // 8] | m) if v else (raw[base + i // 8] & ~m)


PERMANENT_CARDS = ("extras", "profile")   # shown without a quantity: count 1 = obtained, 0 = not


def card_rules(cat, count, obtained, new):
    """the game's card rules -> (count, obtained, new):
    Extras / Profile are permanent unlocks: count 1 when obtained, 0 when not (either one set = obtained).
    Match cards get used up: count 0-99, and a card you hold has been obtained (count 0 + obtained = used up).
    NEW only sits on an obtained card."""
    obtained = bool(obtained) or count > 0
    if cat in PERMANENT_CARDS:
        count = 1 if obtained else 0
    return count, obtained, bool(new) and obtained


def normalize_cards(raw):
    """put every card in the save in line with card_rules; returns {category: number of cards changed}"""
    changed = {}
    for cat, (_, n, _, _) in CARD_CATS.items():
        for i in range(n):
            c, o, w = card_get(raw, cat, i)
            fixed = card_rules(cat, min(c, CARD_MAX), o, w)
            if fixed != (c, o, w):
                card_set(raw, cat, i, *fixed)
                changed[cat] = changed.get(cat, 0) + 1
    return changed


def report_card_fixes(changed):
    for cat, k in changed.items():
        what = ("count set to match obtained (1 / 0)" if cat in PERMANENT_CARDS
                else "count capped at 99 / obtained set on held cards / NEW removed from cards not obtained")
        print(f"note: {k} {cat} card(s) put in line with the game's rules: {what}")


def records_get(raw):
    return {row: dict(zip(("wins", "losses", "draws"), raw[RECORDS_AT + 3 * k:RECORDS_AT + 3 * k + 3]))
            for k, row in enumerate(RECORD_ROWS)}


def card_label(cat, i):
    return f"{i + 1:02d} {CARD_NAMES[cat][i]}" if cat != "extras" else f"{i + 1:03d} {CARD_NAMES[cat][i]}"


# ---------------------------------------------------------------------------
# Story Mode

def chapter(week):
    # confirmed for weeks 0-31. The show list (msg_subtitle) has 60 weeks but the chapters stop at 12-4 (48):
    # weeks 32-43 repeat Unforgiven / No Mercy / Survivor Series, maybe a second route. Unconfirmed past 31.
    return f"{week // 4 + 1}-{week % 4 + 1}" + ("" if week < 32 else " (unconfirmed)")


def week_show(week):
    return (STORY_SHOWS[week] if week < len(STORY_SHOWS) else "?") + ("" if week < 32 else " (unconfirmed)")


def story_condition(health, durability):
    """the icon the game picks (ov1 0x020C0184): 2+ health values at 0 -> 5, else by health[0] vs the maximum"""
    if sum(1 for h in health if h == 0) >= 2:
        return 5
    unit = ((10 * durability + 100) & 0xFF) // 10
    h = health[0]
    for icon, k in enumerate((2, 4, 6, 8)):
        if h <= unit * k:
            return icon
    return 4


DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def day_name(d):
    return DAYS[d] if d < 7 else "?"


def story_card_get(p, cat, i):
    """(count, obtained, new) of Story card i in Story record bytes p"""
    cnt, n, ob, nw = STORY_CARDS[cat]
    bit = lambda base: bool(p[base + i // 8] >> (i % 8) & 1)
    return p[cnt + i], bit(ob), bit(nw)


def story_card_set(p, cat, i, count, obtained, new):
    cnt, n, ob, nw = STORY_CARDS[cat]
    p[cnt + i] = count
    for base, v in ((ob, obtained), (nw, new)):
        m = 1 << (i % 8)
        p[base + i // 8] = (p[base + i // 8] | m) if v else (p[base + i // 8] & ~m)


def health_for_condition(icon, health, durability):
    """health values that give Condition icon 'icon' (the reverse of story_condition). Only health[0]
    moves (that's the one the game changes after a match); zeros elsewhere are filled back up."""
    full = (100 + 10 * durability) & 0xFF
    unit = ((10 * durability + 100) & 0xFF) // 10
    h = list(health)
    if icon == 5:
        h[0], h[1] = 0, 0
        return h
    h = [x if x else full for x in h]
    h[0] = full if icon == 4 else unit * (2 * icon + 2)
    return h


def story_slots_used(raw):
    return [n for n in range(STORY_COUNT) if story_off(n) + STORY_SIZE <= len(raw) and raw[STORY_USED + n] == 1]


def show(raw, names=None):
    print(f"size 0x{len(raw):X} bytes")
    for name, ok in check(raw):
        print(f"  CRC {name}: {'ok' if ok else 'BAD'}")
    ent = lambda i: f"{i}" + (f" ({names[ENTRANCE_NAMES_AT + i].strip()})" if names and i <= 30 else "")
    for n in range(SLOT_COUNT):
        s = SLOT_BASE + n * SLOT_SIZE
        # unwritten EEPROM reads 0xFF, so trust the header's used byte, not the slot
        if s + SLOT_SIZE > len(raw) or raw[0x28 + n] != 1:
            continue
        r = raw[s:s + SLOT_SIZE]
        name = bytes(r[F_NAME:F_NAME + 40]).decode("utf-16le").split("\0")[0]
        moves = struct.unpack_from("<28H", r, F_MOVES)
        print(f"\nOriginal {n + 1} @0x{s:X}: '{name}'")
        print(f"  brand {BRAND_NAMES.get(r[F_BRAND], r[F_BRAND])}")
        print(f"  Durability {r[F_DUR]}  Power {r[F_POWER]}  Submission {r[F_SUB]}  Speed {r[F_SPEED]}")
        print(f"  entrance {ent(r[F_ENTRANCE])}   music {ent(r[F_MUSIC])}")
        print(f"  body type {r[F_BODY] + 1}  height {r[F_HEIGHT] + 1}  skin T{skin_tone_show(r[F_SKIN])}"
              f" Bright{r[F_SKIN + 2] + 1} Brill{r[F_SKIN + 1] + 1}")
        hd = []
        for hname, (t, _, _) in HEAD_MENUS.items():
            h = head_to_json(hname, struct.unpack_from("<I", r, F_PARTS + 4 * t)[0])
            hd.append(f"{hname} {h['menu'] if h['menu'] is not None else h.get('raw_id')}")
        print("  head: " + ", ".join(hd))
        an = animal_to_json(struct.unpack_from("<I", r, F_PARTS + 4 * 57)[0])
        if an.get("menu"):
            print(f"  animal costume: {an['name']}")
        if MOVESET:
            for label, val in decode_moveset(moves, names).items():
                print(f"    {label:22} {val}")
        else:
            print(f"  moves: {' '.join(f'{x:04X}' for x in moves)}")
    show_story(raw)
    show_cards(raw, full=False)


def show_story(raw):
    for n in story_slots_used(raw):
        p = raw[story_off(n):story_off(n) + STORY_SIZE]
        c = raw[rec_off(STORY_CAW_FIRST + n):rec_off(STORY_CAW_FIRST + n) + SLOT_SIZE]
        name = bytes(c[F_NAME:F_NAME + NAME_BYTES]).decode("utf-16le").split("\0")[0]
        t = struct.unpack_from("<I", p, S_TIME)[0]
        wk = p[S_WEEK]
        health = list(p[S_HEALTH:S_HEALTH + 5])
        show_name = week_show(wk)
        print(f"\nStory save {n + 1}: '{name}'  Chapter {chapter(wk)} (week {wk}, {show_name})  "
              f"time {min(t // 3600, 99):02d}:{min(t // 60 % 60, 59):02d}  ${struct.unpack_from('<I', p, S_MONEY)[0]}")
        print(f"  brand {BRAND_NAMES.get(c[F_BRAND], c[F_BRAND])}  day {p[S_DAY]} ({day_name(p[S_DAY])})")
        print(f"  Durability {c[F_DUR]}  Power {c[F_POWER]}  Submission {c[F_SUB]}  Speed {c[F_SPEED]}")
        print(f"  main health {health[0]} of {100 + 10 * c[F_DUR]}  Condition icon "
              f"{CONDITION_ICONS[story_condition(health, c[F_DUR])]}")
        print(f"  read-only: other health values {health[1:]}")
        tp = struct.unpack_from("<4H", p, S_TRAIN)
        print("  read-only: training points " + ", ".join(f"{k} {v}" for k, v in zip(TRAIN_STATS, tp)))
        for k, (g, _) in enumerate(GYMS):
            v = struct.unpack_from("<6H", p, S_RANK + 12 * k)
            f = lambda x: "---" if x == RANK_EMPTY else str(x)
            if any(x != RANK_EMPTY for x in v):
                print(f"  read-only: {g:16} number {' / '.join(map(f, v[:3]))}   score {' / '.join(map(f, v[3:]))}")
        held = [f"{cat} {card_label(cat, i)}" + (f" x{story_card_get(p, cat, i)[0]}" if cat == "match" else "")
                for cat, (_, n_, _, _) in STORY_CARDS.items() for i in range(n_)
                if story_card_get(p, cat, i)[0] or story_card_get(p, cat, i)[1]]
        if held:
            print("  Story cards: " + ", ".join(held))


def show_cards(raw, full=False):
    """full=False: one summary line per category + the cards you have; full=True: every card"""
    if len(raw) < 0x180:
        return
    print("\nCards" + ("" if full else " (svr_save.py cards FILE lists every one)"))
    for cat, (_, n, _, _) in CARD_CATS.items():
        have = [(i, *card_get(raw, cat, i)) for i in range(n)]
        got = [h for h in have if h[1] or h[2]]
        print(f"  {cat}: {len(got)} of {n} obtained")
        for i, cnt, ob, nw in (have if full else got):
            flags = (" obtained" if ob else "") + (" NEW" if nw else "")
            qty = f"x{cnt}" if cat == "match" else ""
            print(f"    {card_label(cat, i):40} {qty:4}{flags}")
    rec = records_get(raw)
    print("  record (W-L-D): " + ", ".join(f"{k} {v['wins']}-{v['losses']}-{v['draws']}" for k, v in rec.items()))


def parse_move(label, text):
    """'finisher_inside', 'FG362' -> 0x16A4 ; 'taunt', 'TA10' -> 10 ; plain numbers pass through"""
    labels = [m[0] for m in MOVESET]
    if label not in labels:
        sys.exit(f"unknown move slot '{label}'. Pick one of: {', '.join(labels)}")
    idx = labels.index(label)
    cat = MOVESET[idx][1]
    t = text.strip().upper()
    if t.isdigit():
        return idx, int(t)
    pre, num = t[:2], int(t[2:])
    codes = {v[0]: k for k, v in MOVE_CATS.items()}
    if pre not in codes:
        sys.exit(f"'{text}': category must be one of {', '.join(codes)}")
    if cat is None:                       # finisher: any category, packed with the number
        return idx, (num << 4) | codes[pre]
    if codes[pre] != cat:
        # the game might cope, but it's not something we've tested
        sys.exit(f"{label} holds {MOVE_CATS[cat][0]} moves, not {pre}")
    return idx, num


# ---------------------------------------------------------------------------
# JSON export / import
#
# Rule of thumb: anything we understand gets a proper key, anything we don't
# gets stored as hex so nothing is ever lost. As we decode more bytes, they
# move out of the hex blobs and into real keys (bump FORMAT_VERSION then).

FORMAT_VERSION = 10
SLOTS_END = SLOT_BASE + SLOT_COUNT * SLOT_SIZE      # 0x600, everything after is unused (so far)

# the bits of a CAW slot we haven't figured out yet, as (start, end) inside the slot
SLOT_UNKNOWN = [(0x0A, F_PARTS), (F_SKIN + 3, F_MOVES), (F_NAME + 22, SLOT_SIZE)]
SLOT_UNKNOWN_V5 = [(0x09, F_PARTS), (F_SKIN + 3, F_MOVES), (F_NAME + 22, SLOT_SIZE)]
SLOT_UNKNOWN_V1 = [(0x06, F_MOVES), (F_NAME + 22, SLOT_SIZE)]   # for reading old JSON
SLOT_UNKNOWN_V2 = [(0x08, F_PARTS), (F_SKIN + 3, F_MOVES), (F_NAME + 22, SLOT_SIZE)]
NAME_BYTES = 22                                      # 10 UTF-16 chars + terminator, the safe size


def blob(b):
    """bytes -> JSON. Long runs of one value (0xFF = never written) get squashed."""
    b = bytes(b)
    if len(b) > 8 and len(set(b)) == 1:
        return {"fill": f"{b[0]:02X}", "length": len(b)}
    return b.hex(" ").upper()


def unblob(v, where):
    """the reverse of blob(); 'where' is just for friendlier error messages"""
    if isinstance(v, dict):
        return bytes([int(v["fill"], 16)]) * int(v["length"])
    try:
        return bytes.fromhex(v)
    except (ValueError, TypeError):
        sys.exit(f"{where}: that's not valid hex")



# --- body / head helpers -----------------------------------------------------

def unpack_colour(v):
    """part u32 -> menu-style colour (1-64 each)"""
    return {"tone": ((v >> 14) & 63) + 1,
            "brightness": ((v >> 26) & 63) + 1,
            "brilliance": ((v >> 20) & 63) + 1}


def pack_colour(c, where):
    for k in ("tone", "brightness", "brilliance"):
        if not 1 <= int(c[k]) <= 64:
            sys.exit(f"{where}.{k}: colours go 1-64")
    return ((int(c["tone"]) - 1) << 14) | ((int(c["brilliance"]) - 1) << 20) | \
           ((int(c["brightness"]) - 1) << 26)


def head_to_json(name, v):
    """one head part field -> {"menu": N, "colour": {...}}"""
    _, has_none, ids = HEAD_MENUS[name]
    pid = v & 0x3FFF
    if v == 0:
        return {"menu": 0, "name": HEAD_NAMES[name][0]}   # None
    out = {}
    if pid in ids:
        i = ids.index(pid)
        out["menu"] = i if has_none else i + 1
        out["name"] = HEAD_NAMES[name][i]                  # info only, import ignores it
        if out["menu"] in HEAD_UNLOCKS.get(name, {}):
            out["unlock_card"] = HEAD_UNLOCKS[name][out["menu"]]
    else:
        # not in the menu list (hacked or unused item) - keep the raw id instead
        out["menu"] = None
        out["raw_id"] = f"0x{pid:04X}"
    out["colour"] = unpack_colour(v)
    return out


def head_from_json(name, h, where):
    _, has_none, ids = HEAD_MENUS[name]
    if h.get("menu") is None:
        if "raw_id" not in h:
            sys.exit(f"{where}: needs a 'menu' number (or a 'raw_id')")
        pid = int(h["raw_id"], 16)
    else:
        m = int(h["menu"])
        lo, hi = (0, len(ids) - 1) if has_none else (1, len(ids))
        if not lo <= m <= hi:
            sys.exit(f"{where}.menu: {name} goes {lo}-{hi}" + (" (0 = None)" if has_none else ""))
        pid = ids[m if has_none else m - 1]
    if pid == 0:
        return 0                                  # None stores a plain 0, colour and all
    return pid | pack_colour(h["colour"], f"{where}.colour")


def costume_to_json(key, v):
    """upper/lower costume field -> {"base": B, "pattern": P, ...} (base 0 = None)"""
    _, bases = COSTUME_MENUS[key]
    pid = v & 0x3FFF
    if v == 0:
        return {"base": 0, "name": "None"}
    for bi, (bname, items) in enumerate(bases):
        for pi, (sid, nm, card) in enumerate(items):
            if sid == pid:
                out = {"base": bi + 1, "pattern": pi + 1, "base_name": bname, "name": nm}
                if card:
                    out["unlock_card"] = card
                out["colour"] = unpack_colour(v)
                return out
    return {"base": None, "raw_id": f"0x{pid:04X}", "colour": unpack_colour(v)}


def costume_from_json(key, c, where):
    _, bases = COSTUME_MENUS[key]
    if c.get("base") is None:
        if "raw_id" not in c:
            sys.exit(f"{where}: needs 'base' and 'pattern' (or a 'raw_id')")
        pid = int(c["raw_id"], 16)
    else:
        b = int(c["base"])
        if b == 0:
            return 0
        if not 1 <= b <= len(bases):
            sys.exit(f"{where}.base: {key} goes 0-{len(bases)} (0 = None)")
        items = bases[b - 1][1]
        p = int(c.get("pattern", 1))
        if not 1 <= p <= len(items):
            sys.exit(f"{where}.pattern: {bases[b - 1][0]} has patterns 1-{len(items)}")
        pid = items[p - 1][0]
    return pid | pack_colour(c["colour"], f"{where}.colour")


def animal_to_json(v):
    pid = v & 0x3FFF
    ids = [a for a, _, _ in ANIMAL_COSTUME[1]]
    if v == 0:
        return {"menu": 0, "name": "None"}
    if pid in ids:
        i = ids.index(pid)
        return {"menu": i, "name": ANIMAL_COSTUME[1][i][1], "colour": unpack_colour(v)}
    return {"menu": None, "raw_id": f"0x{pid:04X}", "colour": unpack_colour(v)}


def animal_from_json(a, where):
    if a.get("menu") is None:
        if "raw_id" not in a:
            sys.exit(f"{where}: needs a 'menu' number (or a 'raw_id')")
        pid = int(a["raw_id"], 16)
    else:
        m = int(a["menu"])
        if not 0 <= m <= 3:
            sys.exit(f"{where}.menu: animal costume goes 0-3 (0 None, 1 Bear, 2 Panda, 3 Tiger)")
        pid = ANIMAL_COSTUME[1][m][0]
    if pid and "colour" not in a:
        sys.exit(f"{where}: needs a 'colour' (tone / brightness / brilliance 1-64)")
    return 0 if pid == 0 else pid | pack_colour(a["colour"], f"{where}.colour")


def _folder(pid):
    return (pid >> 1) & 0x3F


def upper_choices(t, ver=None):
    """the numbered menu for one attire field: list of (save id, name, card, blocks) where index 0 = None.
    top base is handled separately (garment + pattern).
    Part 1 and part 2 both number the full list (JSON v5+). The game shortens one slot's list when the
    other holds something (ov6 0x020CA8D0): paint/logo in one slot -> only items in the other, and the
    other way round. JSON v4 numbered upper part 2 in the paint/logo-only list, kept for old files."""
    lst = ATTIRE_LISTS[t]
    slot = ATTIRE_AREAS[t][1]
    if slot == "base":
        return [lst[0]] + [e for e in lst if _folder(e[0]) == 2]
    if slot == "part2" and ver is not None and ver < 5:
        return [lst[0]] + [e for e in lst[1:] if _folder(e[0]) in PAINT_FOLDERS]
    return lst


def garment_patterns(g):
    """top base: garment 1-8 -> its pattern list (folder g + 1)"""
    return [e for e in UPPER_LISTS[0] if _folder(e[0]) == g + 1]


def none_pid(t, body_item):
    """save id of a base's None (bare skin). Limb/top bases use the body type's item; the trunks base
    is always folder 1 item 1 (body type 4 Ryback save, 2026-12-03) - the game never rewrites it."""
    return TRUNKS_NONE if t == 23 else (body_item << 7) | 3


def upper_to_json(t, v, body_item):
    area, slot = ATTIRE_AREAS[t]
    pid = v & 0x3FFF
    col = unpack_colour(v)
    if slot == "base":
        if pid == none_pid(t, body_item):         # None = bare skin (follows the body type, not on trunks)
            out = {"garment": 0} if t == 0 else {"pattern": 0}
            out["name"] = "None"
            out["colour"] = col
            return out
        if t == 0:
            g = _folder(pid) - 1
            if 1 <= g <= 8:
                pats = garment_patterns(g)
                ids = [e[0] for e in pats]
                if pid in ids:
                    i = ids.index(pid)
                    out = {"garment": g, "garment_name": GARMENTS[g], "pattern": i + 1, "name": pats[i][1]}
                    if pats[i][3]:
                        out["blocks_parts"] = True
                    if pats[i][2]:
                        out["unlock_card"] = pats[i][2]
                    out["colour"] = col
                    return out
        else:
            ch = upper_choices(t)
            ids = [e[0] for e in ch]
            if pid in ids[1:]:
                i = ids.index(pid, 1)
                out = {"pattern": i, "name": ch[i][1]}
                if ch[i][3]:
                    out["blocks_parts"] = True     # info: the game removes this area's parts (Metallic)
                out["colour"] = col
                return out
        return {"raw_id": f"0x{pid:04X}", "colour": col}
    if v == 0:
        return {"menu": 0, "name": "None"}
    ch = upper_choices(t)
    ids = [e[0] for e in ch]
    if pid in ids[1:]:
        i = ids.index(pid, 1)
        out = {"menu": i, "name": ch[i][1]}
        if ch[i][2]:
            out["unlock_card"] = ch[i][2]
        out["colour"] = col
        return out
    return {"menu": None, "raw_id": f"0x{pid:04X}", "colour": col}


def upper_from_json(t, o, body_item, where, ver=FORMAT_VERSION):
    area, slot = ATTIRE_AREAS[t]
    if "raw_id" in o:
        return (int(o["raw_id"], 16) & 0x3FFF) | pack_colour(o["colour"], where + ".colour")
    if slot == "base":
        if t == 0:
            g = int(o["garment"])
            if g == 0:
                pid = none_pid(t, body_item)
            else:
                if not 1 <= g <= 8:
                    sys.exit(f"{where}.garment: goes 0-8 (0 None, " + ", ".join(
                        f"{i} {n}" for i, n in enumerate(GARMENTS) if i) + ")")
                pats = garment_patterns(g)
                p = int(o.get("pattern", 1))
                if not 1 <= p <= len(pats):
                    sys.exit(f"{where}.pattern: {GARMENTS[g]} has patterns 1-{len(pats)}")
                pid = pats[p - 1][0]
        else:
            ch = upper_choices(t, ver)
            p = int(o["pattern"])
            if not 0 <= p < len(ch):
                sys.exit(f"{where}.pattern: goes 0-{len(ch) - 1} (0 = None)")
            pid = none_pid(t, body_item) if p == 0 else ch[p][0]
        v = pid | pack_colour(o["colour"], where + ".colour")
        if t != 23 and pid == none_pid(t, body_item):
            # bare skin: the game sets the stored tone from the body type (BODY_TYPE_TONE), so a
            # body type change in the JSON gets the same colours the game would give it
            tone = BODY_TYPE_TONE.get(item_type(body_item), {}).get(t, 2)
            v = (v & ~(63 << 14)) | (tone << 14)
        return v
    if o.get("menu") is None:
        sys.exit(f"{where}: needs a 'menu' number (or a 'raw_id')")
    ch = upper_choices(t, ver)
    m = int(o["menu"])
    if not 0 <= m < len(ch):
        sys.exit(f"{where}.menu: goes 0-{len(ch) - 1} (0 = None)")
    if m == 0:
        return 0
    return ch[m][0] | pack_colour(o["colour"], where + ".colour")


def attire_notes(r, areas, where):
    """warn about combinations the game's menus won't let you build (the save still takes them)"""
    part = lambda t: struct.unpack_from("<I", r, F_PARTS + 4 * t)[0] & 0x3FFF
    by_area = {}
    for t, (area, sl) in areas.items():
        by_area.setdefault(area, {})[sl] = t
    for area, slots in by_area.items():
        pid = part(slots["base"])
        parts = [part(slots[k]) for k in ("part1", "part2") if k in slots]
        # Metallic (flag 0x40) hides the area's parts in game
        if any(e[0] == pid and e[3] for e in ATTIRE_LISTS[slots["base"]]) and any(parts):
            print(f"note: {where}.{area}: Metallic base - the parts stay in the save "
                  f"(and stay picked, greyed out, in the menu) but the game doesn't draw them", file=sys.stderr)
        # Part 1 + Part 2: the menus allow one paint/logo and one item, never two of a kind
        if len(parts) == 2 and all(parts):
            kinds = ["paint" if _folder(p) in PAINT_FOLDERS else "item" for p in parts]
            if kinds[0] == kinds[1]:
                what = "body paint / logos" if kinds[0] == "paint" else "items (belt / pad / boots / accessory)"
                print(f"note: {where}.{area}: part1 and part2 are both {what} - the game's menus never "
                      f"allow that (one paint/logo + one item), untested how it shows in game", file=sys.stderr)


def upper_json(r, areas=UPPER_AREAS):
    body_item = BODY_TYPE_ITEM.get(r[F_BODY] + 1, 0)
    out = {}
    for t, (area, slot) in areas.items():
        out.setdefault(area, {})[slot] = upper_to_json(t, struct.unpack_from("<I", r, F_PARTS + 4 * t)[0], body_item)
    return out


# skin tone has an odd offset: stored = tone - 3 as a signed byte. Tone 3 is stored 0, 50 is 47, and
# tones 1-2 wrap below zero: Ryback (3DS save, tone 2) has 0xFF, so tone 1 should be 0xFE.
def skin_tone_show(b):
    return (b + 2) % 64 + 1


def skin_tone_store(t):
    return (int(t) - 3) & 0xFF


def _depth(o):
    if isinstance(o, dict):
        return 1 + max((_depth(v) for v in o.values()), default=0)
    if isinstance(o, list):
        return 1 + max((_depth(v) for v in o), default=0)
    return 0


def dump_json(obj, f, width=120):
    """json.dump with indent 2, except small things go on one line when they fit: lists / objects of
    plain values, and objects one level deeper than that (a part with its colour, one card, ...)"""
    def enc(o, ind, key_len=0):
        flat = json.dumps(o, ensure_ascii=False)
        if not isinstance(o, (dict, list)) or (_depth(o) <= 2 and len(flat) + ind + key_len <= width):
            return flat
        pad = " " * (ind + 2)
        if isinstance(o, dict):
            if not o:
                return "{}"
            items = [f"{pad}{json.dumps(k, ensure_ascii=False)}: "
                     f"{enc(v, ind + 2, len(json.dumps(k, ensure_ascii=False)) + 2)}" for k, v in o.items()]
            return "{\n" + ",\n".join(items) + "\n" + " " * ind + "}"
        if not o:
            return "[]"
        return "[\n" + ",\n".join(pad + enc(v, ind + 2) for v in o) + "\n" + " " * ind + "]"
    f.write(enc(obj, 0) + "\n")


def caw_to_json(r, names=None):
    """one 0x180-byte CAW record in use -> JSON dict (everything but slot / in_use)"""
    nm = lambda i: names[ENTRANCE_NAMES_AT + i].strip() if names and 0 <= i <= 30 else None
    moves = struct.unpack_from("<28H", r, F_MOVES)
    if MOVESET:
        labels = [m[0] for m in MOVESET]
        decoded = decode_moveset(moves, names)
        mv = {k: decoded[k] for k in labels}
    else:  # no svr_tables.py around - fall back to raw numbers
        mv = {f"u16_{i:02d}": v for i, v in enumerate(moves)}
    slot = {
        "name": bytes(r[F_NAME:F_NAME + NAME_BYTES]).decode("utf-16le").split("\0")[0],
        "brand": BRAND_NAMES.get(r[F_BRAND], r[F_BRAND]),
        # same order as the in-game menu (the bytes themselves are stored
        # power, submission, speed, durability - import goes by key, so order doesn't matter)
        "stats": {"durability": r[F_DUR], "power": r[F_POWER],
                  "submission": r[F_SUB], "speed": r[F_SPEED]},
        "entrance": {"id": r[F_ENTRANCE], "name": nm(r[F_ENTRANCE])},
        "music": {"id": r[F_MUSIC], "name": nm(r[F_MUSIC])},
        "moves": mv,
        "body": {
            "body_type": r[F_BODY] + 1,
            "height": r[F_HEIGHT] + 1,
            "skin": {"tone": skin_tone_show(r[F_SKIN]),
                     "brightness": r[F_SKIN + 2] + 1,
                     "brilliance": r[F_SKIN + 1] + 1},
        },
        "head": {name: head_to_json(name, struct.unpack_from("<I", r, F_PARTS + 4 * t)[0])
                 for name, (t, _, _) in HEAD_MENUS.items()},
        "upper_body": upper_json(r),
        "lower_body": upper_json(r, LOWER_AREAS),
        "costume": {
            "upper": costume_to_json("upper", struct.unpack_from("<I", r, F_PARTS + 4 * 54)[0]),
            "lower": costume_to_json("lower", struct.unpack_from("<I", r, F_PARTS + 4 * 55)[0]),
            "animal": animal_to_json(struct.unpack_from("<I", r, F_PARTS + 4 * 57)[0]),
        },
        "unknown": {f"+0x{a:03X}-0x{b - 1:03X}": blob(r[a:b]) for a, b in SLOT_UNKNOWN},
    }
    # part fields not matched to a menu (none left since v8 - kept so nothing could ever be lost)
    left = {f"type_{t:02d}_+0x{F_PARTS + 4 * t:02X}": (lambda v: {"id": f"0x{v & 0x3FFF:04X}", **unpack_colour(v)})(
        struct.unpack_from("<I", r, F_PARTS + 4 * t)[0])
        for t in range(58) if t not in HEAD_TYPES | COSTUME_TYPES | {57} | UPPER_TYPES | LOWER_TYPES}
    slot["moves"] = slot.pop("moves")          # look first, then moves (import goes by key, order is free)
    slot["unknown"] = slot.pop("unknown")
    if left:
        slot["other_parts"] = left
    # name bytes past the terminator should be zero - if not, keep them so we don't lose anything
    tail = r[F_NAME:F_NAME + NAME_BYTES]
    txt = slot["name"].encode("utf-16le")
    if bytes(tail[len(txt):]).strip(b"\0"):
        slot["unknown"]["name_area_raw"] = blob(tail)
    return slot


SAVE_HELP = {
    "editing": "Edit the named values, then: svr_save.py import this.json -o new.dsv. Checksums are redone on import. "
               "Everything under 'raw' (and any 'unknown') is bytes not decoded yet: leave it alone.",
    "names": "'name' fields and the text after a move code are labels only; the numbers are what gets written.",
    "cards": "Key = card's place in the in-game list + name. Match: count 0-99 (used up in matches), obtained, new. "
             "Extras / Profile are permanent: just obtained + new (count 1/0 is written to match). "
             "Obtained Extras unlock the arena / CAW item / move. new = the NEW tag (only on obtained cards).",
    "record_table": "The Record screen: wins / losses / draws per difficulty, 0-99 each.",
    "caw": "stats 0-10 bars. brand RAW / SD / ECW. entrance / music id 0-29 = roster IDs, 30 = Original. "
           "body_type 1-5, height 1-8, colours 1-64 like the menu sliders.",
    "parts": "head / upper_body / lower_body: 'menu' = position in the in-game list (0 = None). base 'pattern' "
             "0-25 (0 = None, bare skin); top.base also has 'garment' 0-8. One paint/logo + one item per area. "
             "Pattern 25 Metallic hides that area's parts (they stay in the save). right/left = the CAW's own.",
    "costume": "upper base 0-3 (None, Short Sleeve, Long Sleeve 1, Long Sleeve 2), lower base 0-4 (None, Shorts, "
               "Short Pants, Long Pants 1, Long Pants 2) + pattern; animal menu 0-3 (None, Bear, Panda, Tiger). "
               "Full Pants hides the trunks but they stay in the save.",
    "moves": "'FG362' style codes (anything after the code is a comment). Finishers take any category; "
             "the other slots keep their own.",
    "story": "Story Mode saves 1-3. Editable: money, stats (the Story CAW's own 0-10 bars; training raises "
             "these, not the Original's), health (the main health value, 0 to 100 + 10 x Durability; it sets the "
             "Condition icon), cards (the Story card set: Match and Profile cards won or bought in Story Mode; "
             "Extras cards go straight to the main collection) and the whole 'caw' block. 'read_only' is shown "
             "for reference and ignored on import. Story progress (chapter, week, day, events, training points, "
             "gym rankings, the other health values) can't be edited: it's kept as-is in raw.progress_bytes.",
}
CAW_HELP = {k: SAVE_HELP[k] for k in ("names", "caw", "parts", "costume", "moves")}
CAW_HELP = {"editing": "One CAW from a SvR 2010 (NDS) save. Put it in a save with: svr_save.py --import-caw N "
                       "target.dsv --caw this.json -o new.dsv. 'unknown' = bytes not decoded yet, leave them.",
            **CAW_HELP}


def export_json(raw, foot, names=None):
    u32 = lambda o: f"0x{struct.unpack_from('<I', raw, o)[0]:08X}"
    out = {
        "format": "svr2010-save",
        "format_version": FORMAT_VERSION,
        "help": SAVE_HELP,
        "progress": progress_to_json(raw),
        "caw_slots": [],
    }
    for n in range(SLOT_COUNT):
        s = SLOT_BASE + n * SLOT_SIZE
        r = raw[s:min(s + SLOT_SIZE, len(raw))]
        slot = {"slot": n + 1, "in_use": raw[0x28 + n] == 1 and len(r) == SLOT_SIZE}
        if slot["in_use"]:
            slot.update(caw_to_json(r, names))
        else:   # empty (or not even in the file) - keep whatever bytes are there
            slot["raw"] = {"used_flag_byte": raw[0x28 + n], "bytes": blob(r) if r else None}
        out["caw_slots"].append(slot)
    out["story_slots"] = [story_to_json(raw, n, names) for n in range(STORY_COUNT)]
    rw = {
        "save_size": len(raw),
        # DeSmuME's footer, kept so import writes a .dsv DeSmuME will take
        "desmume_footer": foot.decode("latin-1") if foot else None,
        "checksums": {
            "header_0x20": u32(0x20),
            "cards_0x24": u32(0x24),
            "caw_records_0x34": [u32(0x34 + 4 * n) for n in range(CAW_RECORDS)],
            "story_0x58": [u32(STORY_CRC + 4 * n) for n in range(STORY_COUNT)],
        },
        "header_0x064-0x07F": blob(raw[0x64:0x80]),
        # CAW records 6-8 (0xA80-0xEFF): the save code allows 9 records but nothing uses the last three
        "spare_caw_records": [{"record": n, "used_flag_byte": raw[0x28 + n],
                               "bytes": blob(raw[rec_off(n):rec_off(n) + SLOT_SIZE])}
                              for n in range(STORY_CAW_FIRST + STORY_COUNT, CAW_RECORDS)],
    }
    if len(raw) > STORY_END:
        rw["after_story_0x13E0"] = blob(raw[STORY_END:])
    out["raw"] = rw
    return out


def progress_to_json(raw):
    """the 0x080 block: cards + record table"""
    cards, spare, pad = {}, {}, {}
    for cat, (cnt, n, ob, nw) in CARD_CATS.items():
        cards[cat] = {}
        for i in range(n):
            c, o, w = card_get(raw, cat, i)
            if cat in PERMANENT_CARDS:   # count is just obtained again (1 / 0)
                cards[cat][card_label(cat, i)] = {"obtained": o or c > 0, "new": w}
            else:
                cards[cat][card_label(cat, i)] = {"count": c, "obtained": o, "new": w}
        nb = CARD_BITS_LEN[cat]
        for kind, base in (("obtained", ob), ("new", nw)):
            bits = int.from_bytes(raw[base:base + nb], "little") & ~((1 << n) - 1)
            if bits:   # bits past the last card - never seen set, kept just in case
                spare.setdefault(cat, {})[kind] = f"0x{bits:X}"
    for a, b in CARD_PADDING:
        if any(raw[a:b]):
            pad[f"0x{a:03X}"] = blob(raw[a:b])
    unk = {
        "0x080": f"0x{struct.unpack_from('<I', raw, 0x80)[0]:08X}",
        "0x084": f"0x{struct.unpack_from('<I', raw, 0x84)[0]:08X}",
        "0x168": raw[0x168],
        "0x169-0x17F": blob(raw[0x169:0x180]),
    }
    if spare:
        unk["card_spare_bits"] = spare
    if pad:
        unk["card_padding"] = pad
    return {"cards": cards, "record_table": records_get(raw), "unknown": unk}


def story_to_json(raw, n, names=None):
    """Story save n (0-2): its progress record and its CAW (record 3 + n)"""
    out = {"slot": n + 1}
    cr = STORY_CAW_FIRST + n
    c = raw[rec_off(cr):rec_off(cr) + SLOT_SIZE]
    p = raw[story_off(n):story_off(n) + STORY_SIZE]
    caw_used = raw[0x28 + cr] == 1 and len(c) == SLOT_SIZE
    prog_used = raw[STORY_USED + n] == 1 and len(p) == STORY_SIZE
    out["in_use"] = caw_used and prog_used
    rw = {}
    if prog_used:
        t = struct.unpack_from("<I", p, S_TIME)[0]
        wk = p[S_WEEK]
        health = list(p[S_HEALTH:S_HEALTH + 5])
        dur = c[F_DUR] if caw_used else 0
        cards = {}
        for cat, (_, n_, _, _) in STORY_CARDS.items():
            cards[cat] = {}
            for i in range(n_):
                c_, o_, w_ = story_card_get(p, cat, i)
                cards[cat][card_label(cat, i)] = ({"obtained": o_ or c_ > 0, "new": w_} if cat in PERMANENT_CARDS
                                                  else {"count": c_, "obtained": o_, "new": w_})
        # v10: only these are editable. Everything else in the record (calendar, events, training points,
        # gym rankings, the other four health values...) is kept as-is in raw.progress_bytes.
        out["progress"] = {
            "money": struct.unpack_from("<I", p, S_MONEY)[0],
            # the Story CAW's stats (training raises these, not the Original's)
            "stats": ({"durability": c[F_DUR], "power": c[F_POWER], "submission": c[F_SUB], "speed": c[F_SPEED]}
                      if caw_used else None),
            "health": health[0],
            "cards": cards,
            "read_only": {   # shown for reference - edits here are ignored
                "chapter": chapter(wk),
                "show": week_show(wk),
                "day": day_name(p[S_DAY]),
                "time_played": f"{min(t // 3600, 99):02d}:{min(t // 60 % 60, 59):02d}",
                "health_full": 100 + 10 * dur,
                "condition": CONDITION_ICONS[story_condition(health, dur)],
            },
        }
        rw["progress_bytes"] = blob(p)
    else:
        rw["progress_used_flag_byte"] = raw[STORY_USED + n]
        rw["progress_bytes"] = blob(p) if p else None
    if caw_used:
        out["caw"] = caw_to_json(c, names)
        if prog_used:
            out["caw"].pop("stats")    # shown in progress.stats instead
    else:
        rw["caw_used_flag_byte"] = raw[0x28 + cr]
        rw["caw_bytes"] = blob(c) if c else None
    if rw:
        out["raw"] = rw
    return out


def parse_move_value(label, v, where):
    """JSON move value -> u16. Accepts 'FG362 Batista Bomb', 'FG362', or a raw number."""
    if isinstance(v, int):
        return v
    code = str(v).strip().split(" ")[0]
    if code.isdigit():
        return int(code)
    try:
        return parse_move(label, code)[1]
    except SystemExit as e:              # parse_move bails with a message - add where it came from
        sys.exit(f"{where}: {e}")


ALLOW_OUT_OF_RANGE = False


def caw_from_json(slot, ver, where):
    """JSON dict of one CAW (format version ver) -> 0x180 bytes"""
    r = bytearray(SLOT_SIZE)
    r[F_USED] = 1
    b = slot["brand"]
    r[F_BRAND] = BRANDS[b.upper()] if isinstance(b, str) else int(b)
    for key, off in (("power", F_POWER), ("submission", F_SUB),
                     ("speed", F_SPEED), ("durability", F_DUR)):
        v = int(slot["stats"][key])
        if not 0 <= v <= 255:
            sys.exit(f"{where}.stats.{key}: has to fit in a byte (game uses 0-10)")
        if v > 10 and not ALLOW_OUT_OF_RANGE:
            # 33 in Durability loaded fine but broke the bar display (empty bar, 5/8 counter)
            sys.exit(f"{where}.stats.{key} = {v}: the bars only go to 10. "
                     f"Add --allow-out-of-range if you want to test it on purpose.")
        r[off] = v
    for key, off in (("entrance", F_ENTRANCE), ("music", F_MUSIC)):
        v = slot[key]
        r[off] = int(v["id"] if isinstance(v, dict) else v)

    name = slot["name"].encode("utf-16le")
    if len(name) > NAME_BYTES - 2:
        sys.exit(f"{where}.name: 10 characters max (that's all we know is safe)")
    r[F_NAME:F_NAME + NAME_BYTES] = name.ljust(NAME_BYTES, b"\0")

    mv = slot["moves"]
    if MOVESET and "u16_00" not in mv:   # u16_NN keys = exported without svr_tables.py, take them as they are
        for i, (label, _) in enumerate(MOVESET):
            if label not in mv:
                sys.exit(f"{where}.moves: missing '{label}'")
            struct.pack_into("<H", r, F_MOVES + 2 * i, parse_move_value(label, mv[label], f"{where}.moves.{label}"))
    else:
        for i in range(28):
            struct.pack_into("<H", r, F_MOVES + 2 * i, int(mv[f"u16_{i:02d}"]))

    unk = slot["unknown"]
    v1 = ver < 2
    if not v1:
        body = slot["body"]
        for key, lo, hi in (("body_type", 1, 5), ("height", 1, 8)):
            if not lo <= int(body[key]) <= hi:
                sys.exit(f"{where}.body.{key}: goes {lo}-{hi}")
        r[F_BODY] = int(body["body_type"]) - 1
        r[F_HEIGHT] = int(body["height"]) - 1
        sk = body["skin"]
        for k in ("tone", "brightness", "brilliance"):
            if not 1 <= int(sk[k]) <= 64:
                sys.exit(f"{where}.body.skin.{k}: goes 1-64")
        r[F_SKIN] = skin_tone_store(sk["tone"])
        r[F_SKIN + 1] = int(sk["brilliance"]) - 1
        r[F_SKIN + 2] = int(sk["brightness"]) - 1
        for name, (t, _, _) in HEAD_MENUS.items():
            v = head_from_json(name, slot["head"][name], f"{where}.head.{name}")
            struct.pack_into("<I", r, F_PARTS + 4 * t, v)
        v2 = ver < 3
        if not v2:
            cos = slot["costume"]
            for key in ("upper", "lower"):
                t = COSTUME_MENUS[key][0]
                struct.pack_into("<I", r, F_PARTS + 4 * t,
                                 costume_from_json(key, cos[key], f"{where}.costume.{key}"))
            if ver == 3 or ver >= 8:   # v3 and v8+ decode the animal costume; v4-v7 kept it raw in other_parts
                struct.pack_into("<I", r, F_PARTS + 4 * 57, animal_from_json(cos["animal"], f"{where}.costume.animal"))
            # the game stores the upper base (folder) again at +0x08
            r[F_UPPER_BASE] = (struct.unpack_from("<I", r, F_PARTS + 4 * 54)[0] >> 1) & 0x3F
        if ver >= 4:
            bi = BODY_TYPE_ITEM[int(body["body_type"])]
            sections = [("upper_body", UPPER_AREAS)] + ([("lower_body", LOWER_AREAS)] if ver >= 5 else [])
            for sec, areas in sections:
                for t, (area, sl) in areas.items():
                    struct.pack_into("<I", r, F_PARTS + 4 * t, upper_from_json(
                        t, slot[sec][area][sl], bi, f"{where}.{sec}.{area}.{sl}", ver))
                attire_notes(r, areas, f"{where}.{sec}")
        for t in range(58):
            if t in HEAD_TYPES or (t in COSTUME_TYPES and not v2) or (t == 57 and (ver == 3 or ver >= 8)) \
                    or (t in UPPER_TYPES and ver >= 4) or (t in LOWER_TYPES and ver >= 5):
                continue
            key = f"type_{t:02d}_+0x{F_PARTS + 4 * t:02X}"
            if key not in slot.get("other_parts", {}):
                sys.exit(f"{where}.other_parts: missing '{key}'")
            o = slot["other_parts"][key]
            v = (int(o["id"], 16) & 0x3FFF) | pack_colour(o, f"{where}.other_parts.{key}")
            struct.pack_into("<I", r, F_PARTS + 4 * t, v)
        # like the game: the body type picks the base body pieces. Only touch fields
        # that already hold a base body piece (folder 1, item 1-5), keep their colours.
        item = BODY_TYPE_ITEM[int(body["body_type"])]
        for t in BODY_BASE_TYPES:
            v = struct.unpack_from("<I", r, F_PARTS + 4 * t)[0]
            pid = v & 0x3FFF
            if pid & 0x7F == 0x03 and 1 <= pid >> 7 <= 5 and pid >> 7 != item:
                v = (v & ~0x3FFF) | (item << 7) | 0x03
                # the game also resets the stored tone of each bare-skin piece: 2 (menu 3) normally,
                # thighs 26/28 get 1 on type 5, hands 19/21 get 3 on type 3 (Ryback type 3 -> 4 save)
                tone = BODY_TYPE_TONE.get(item_type(item), {}).get(t, 2)
                v = (v & ~(63 << 14)) | (tone << 14)
                struct.pack_into("<I", r, F_PARTS + 4 * t, v)
    for a, b in (SLOT_UNKNOWN_V1 if ver < 2 else SLOT_UNKNOWN_V2 if ver < 3 else
                 SLOT_UNKNOWN_V5 if ver < 6 else SLOT_UNKNOWN):
        key = f"+0x{a:03X}-0x{b - 1:03X}"
        data = unblob(unk[key], f"{where}.unknown.{key}")
        if len(data) != b - a:
            sys.exit(f"{where}.unknown.{key}: should be {b - a} bytes, got {len(data)}")
        r[a:b] = data
    if ver >= 3:   # the game stores the Full Pants base (folder) again at +0x09
        r[F_LOWER_BASE] = (struct.unpack_from("<I", r, F_PARTS + 4 * 55)[0] >> 1) & 0x3F
    if "name_area_raw" in unk:
        r[F_NAME:F_NAME + NAME_BYTES] = unblob(unk["name_area_raw"], where)
    return r


def _bool(v, where):
    if isinstance(v, bool):
        return v
    if v in (0, 1):
        return bool(v)
    sys.exit(f"{where}: true or false")


def _small(v, where, top=CARD_MAX):
    """a count the game caps (cards, record table): 0-99, or 0-255 with --allow-out-of-range"""
    v = int(v)
    if not 0 <= v <= 255:
        sys.exit(f"{where}: has to fit in a byte")
    if v > top and not ALLOW_OUT_OF_RANGE:
        sys.exit(f"{where} = {v}: the game caps this at {top}. Add --allow-out-of-range to write it anyway.")
    return v


def progress_from_json(raw, p, where):
    raw[0x80:0x180] = bytes(0x100)
    struct.pack_into("<I", raw, 0x80, int(p["unknown_0x080"], 16))
    struct.pack_into("<I", raw, 0x84, int(p["unknown_0x084"], 16))
    for cat, sp in p.get("cards_spare_bits", {}).items():
        _, n, ob, nw = CARD_CATS[cat]
        for kind, base in (("obtained", ob), ("new", nw)):
            if kind in sp:
                nb = CARD_BITS_LEN[cat]
                v = int.from_bytes(raw[base:base + nb], "little") | int(sp[kind], 16)
                raw[base:base + nb] = v.to_bytes(nb, "little")
    for a, b in p.get("cards_padding", {}).items():
        data = unblob(b, f"{where}.cards_padding")
        raw[int(a, 16):int(a, 16) + len(data)] = data
    for cat, (_, n, _, _) in CARD_CATS.items():
        seen = set()
        for key, c in p["cards"][cat].items():
            w = f"{where}.cards.{cat}.{key}"
            try:
                i = int(key.split()[0]) - 1     # the number in front is the card; the name is just a label
            except ValueError:
                sys.exit(f"{w}: the key has to start with the card's number")
            if not 0 <= i < n:
                sys.exit(f"{w}: {cat} cards go 1-{n}")
            if i in seen:
                sys.exit(f"{w}: card {i + 1} is listed twice")
            seen.add(i)
            cnt = int(c.get("count", 0))
            if not 0 <= cnt <= CARD_MAX:
                sys.exit(f"{w}.count = {cnt}: " + ("Match cards go 0-99 (the game cuts anything higher to 99)"
                                                   if cat == "match" else "Extras / Profile cards are 0 or 1"))
            card_set(raw, cat, i, *card_rules(cat, cnt, _bool(c.get("obtained", False), f"{w}.obtained"),
                                              _bool(c.get("new", False), f"{w}.new")))
    for k, row in enumerate(RECORD_ROWS):
        r = p["record_table"][row]
        for m, key in enumerate(("wins", "losses", "draws")):
            raw[RECORDS_AT + 3 * k + m] = _small(r[key], f"{where}.record_table.{row}.{key}")
    raw[0x168] = int(p["unknown_0x168"])
    raw[0x169:0x180] = unblob(p["unknown_0x169-0x17F"], f"{where}.unknown_0x169-0x17F")


def story_cards_from_json(r, cards, w):
    """progress.cards -> the Story card set in Story record bytes r (same rules as the main collection)"""
    for cat, (_, n_, _, _) in STORY_CARDS.items():
        seen = set()
        for key, c_ in cards[cat].items():
            wc = f"{w}.cards.{cat}.{key}"
            try:
                i = int(key.split()[0]) - 1
            except ValueError:
                sys.exit(f"{wc}: the key has to start with the card's number")
            if not 0 <= i < n_ or i in seen:
                sys.exit(f"{wc}: {cat} cards go 1-{n_}, each once")
            seen.add(i)
            cnt = int(c_.get("count", 0))
            if not 0 <= cnt <= CARD_MAX:
                sys.exit(f"{wc}.count: Match cards go 0-99, Profile 0 or 1")
            story_card_set(r, cat, i, *card_rules(cat, cnt, _bool(c_.get("obtained", False), f"{wc}.obtained"),
                                                  _bool(c_.get("new", False), f"{wc}.new")))


def story_from_json(raw, s, ver):
    n = int(s["slot"]) - 1
    if not 0 <= n < STORY_COUNT:
        sys.exit(f"story_slots: slot goes 1-{STORY_COUNT}")
    where = f"story_slots[{n + 1}]"
    cr = STORY_CAW_FIRST + n
    if story_off(n) + STORY_SIZE > len(raw):
        sys.exit(f"{where}: save_size is too small to hold this story save")
    p = s.get("progress")
    if "caw" in s:
        caw = dict(s["caw"])
        if ver >= 9 and p is not None and p.get("stats") is not None:
            caw["stats"] = p["stats"]          # v9 keeps the Story stats in progress
        if "stats" not in caw:
            sys.exit(f"{where}: needs progress.stats (the Story CAW's stats)")
        raw[0x28 + cr] = 1
        raw[rec_off(cr):rec_off(cr) + SLOT_SIZE] = caw_from_json(caw, ver, f"{where}.caw")
    else:
        raw[0x28 + cr] = s["caw_used_flag_byte"]
        if s.get("caw_raw"):
            b = unblob(s["caw_raw"], f"{where}.caw_raw")
            raw[rec_off(cr):rec_off(cr) + len(b)] = b
    if p is not None and ver >= 10:
        # v10: start from the record exactly as exported, then put in the editable values only
        w = f"{where}.progress"
        r = bytearray(unblob(s.get("progress_raw"), f"{where}.raw.progress_bytes"))
        if len(r) != STORY_SIZE:
            sys.exit(f"{where}.raw.progress_bytes: should be {STORY_SIZE} bytes, got {len(r)}")
        money = int(p["money"])
        if not 0 <= money <= 0xFFFFFFFF:
            sys.exit(f"{w}.money: has to fit in 32 bits")
        struct.pack_into("<I", r, S_MONEY, money)
        dur = raw[rec_off(cr) + F_DUR] if raw[0x28 + cr] == 1 else 0
        full = (100 + 10 * dur) & 0xFF
        h = int(p["health"])
        if not 0 <= h <= 255:
            sys.exit(f"{w}.health: has to fit in a byte (full = 100 + 10 x Durability = {full})")
        if h > full and not ALLOW_OUT_OF_RANGE:
            sys.exit(f"{w}.health: {h} is above full ({full} = 100 + 10 x Durability {dur})")
        r[S_HEALTH] = h
        story_cards_from_json(r, p["cards"], w)
        raw[STORY_USED + n] = 1
        raw[story_off(n):story_off(n) + STORY_SIZE] = r
    elif p is not None:   # v7-v9 JSON: those listed every field, so the record is rebuilt from them
        w = f"{where}.progress"
        r = bytearray(STORY_SIZE)
        for a, b in (STORY_UNKNOWN if ver >= 9 else STORY_UNKNOWN_V8):
            key = f"+0x{a:03X}-0x{b - 1:03X}"
            data = unblob(p["unknown"][key], f"{w}.unknown.{key}")
            if len(data) != b - a:
                sys.exit(f"{w}.unknown.{key}: should be {b - a} bytes, got {len(data)}")
            r[a:b] = data
        r[S_USED] = 1
        money, t = int(p["money"]), int(p["time_played_seconds"])
        if not 0 <= money <= 0xFFFFFFFF or not 0 <= t <= 0xFFFFFFFF:
            sys.exit(f"{w}: money and time_played_seconds have to fit in 32 bits")
        struct.pack_into("<I", r, S_MONEY, money)
        struct.pack_into("<I", r, S_TIME, t)
        wk, day = int(p["week"]), int(p["day"])
        if not 0 <= wk < len(STORY_SHOWS) and not ALLOW_OUT_OF_RANGE:
            sys.exit(f"{w}.week: goes 0-{len(STORY_SHOWS) - 1} (Chapter 1-1 = 0, 12-4 = 47)")
        if not 0 <= day <= 6 and not ALLOW_OUT_OF_RANGE:
            sys.exit(f"{w}.day: goes 0-6 (0 = Monday)")
        if not 0 <= wk <= 255 or not 0 <= day <= 255:
            sys.exit(f"{w}: week and day have to fit in a byte")
        r[S_WEEK], r[S_DAY] = wk, day
        health = [int(h) for h in p["health"]]
        if len(health) != 5 or not all(0 <= h <= 255 for h in health):
            sys.exit(f"{w}.health: 5 numbers, 0-255 (full = 100 + 10 x Durability)")
        if ver >= 9:
            dur = raw[rec_off(cr) + F_DUR] if raw[0x28 + cr] == 1 else 0
            icon = p.get("condition_icon")
            if icon is not None:
                icon = int(icon)
                if not 0 <= icon <= 5:
                    sys.exit(f"{w}.condition_icon: goes 0-5 (0 worst ... 4 best, 5 = red X)")
                if icon != story_condition(health, dur):   # changed by hand: move health to match it
                    health = health_for_condition(icon, health, dur)
                    print(f"note: {where} Condition icon {icon} -> health set to {health}")
            for k, stat in enumerate(TRAIN_STATS):
                v = int(p["training_points"][stat])
                if not 0 <= v <= 0xFFFF:
                    sys.exit(f"{w}.training_points.{stat}: 0-65535")
                struct.pack_into("<H", r, S_TRAIN + 2 * k, v)
            for k, (g, _) in enumerate(GYMS):
                for part, (key, top) in enumerate((("number", 999), ("score", 9999))):
                    vals = p["gym_rankings"][g][key]
                    if len(vals) != 3:
                        sys.exit(f"{w}.gym_rankings.{g}.{key}: 3 values (rank 1-3, null = empty)")
                    for m, v in enumerate(vals):
                        v = RANK_EMPTY if v is None else int(v)
                        if v != RANK_EMPTY and not 0 <= v <= top and not ALLOW_OUT_OF_RANGE:
                            sys.exit(f"{w}.gym_rankings.{g}.{key}: 0-{top} (what the board shows) or null")
                        if not 0 <= v <= 0xFFFF:
                            sys.exit(f"{w}.gym_rankings.{g}.{key}: has to fit in 16 bits")
                        struct.pack_into("<H", r, S_RANK + 12 * k + 6 * part + 2 * m, v)
            story_cards_from_json(r, p["cards"], w)
        r[S_HEALTH:S_HEALTH + 5] = bytes(health)
        raw[STORY_USED + n] = 1
        raw[story_off(n):story_off(n) + STORY_SIZE] = r
    else:
        raw[STORY_USED + n] = s["progress_used_flag_byte"]
        if s.get("progress_raw"):
            b = unblob(s["progress_raw"], f"{where}.progress_raw")
            raw[story_off(n):story_off(n) + len(b)] = b


def _flatten_v8(j):
    """v8 moved the raw / bookkeeping bits under 'raw', the card unknowns under progress.unknown and
    numbers CAW slots 1-3. Turn it back into the v7 shape so one import path reads both."""
    k = dict(j)
    rw = j["raw"]
    k["file"] = {"save_size": rw["save_size"], "desmume_footer": rw.get("desmume_footer")}
    k["checksums"] = rw["checksums"]
    k["header_unknown"] = {"0x064-0x07F": rw["header_0x064-0x07F"]}
    k["spare_caw_records"] = [{"record": s["record"], "used_flag_byte": s["used_flag_byte"], "raw": s["bytes"]}
                              for s in rw["spare_caw_records"]]
    if "after_story_0x13E0" in rw:
        k["after_story_0x13E0"] = rw["after_story_0x13E0"]
    pr = dict(j["progress"])
    u = pr.pop("unknown")
    pr.update({"unknown_0x080": u["0x080"], "unknown_0x084": u["0x084"], "unknown_0x168": u["0x168"],
               "unknown_0x169-0x17F": u["0x169-0x17F"]})
    if "card_spare_bits" in u:
        pr["cards_spare_bits"] = u["card_spare_bits"]
    if "card_padding" in u:
        pr["cards_padding"] = u["card_padding"]
    k["progress"] = pr
    slots = []
    for s in j["caw_slots"]:
        s = dict(s)
        n = int(s["slot"])
        if not 1 <= n <= SLOT_COUNT:
            sys.exit(f"caw_slots: slot goes 1-{SLOT_COUNT} (Original 1-3), got {n}")
        s["slot"] = n - 1
        if not s.get("in_use"):
            r = s.pop("raw", {}) or {}
            s["used_flag_byte"] = r.get("used_flag_byte", 0)
            s["raw"] = r.get("bytes")
        slots.append(s)
    k["caw_slots"] = slots
    stories = []
    for s in j["story_slots"]:
        s = dict(s)
        r = s.pop("raw", None) or {}
        for a, b in (("progress_used_flag_byte", "progress_used_flag_byte"), ("progress_bytes", "progress_raw"),
                     ("caw_used_flag_byte", "caw_used_flag_byte"), ("caw_bytes", "caw_raw")):
            if a in r:
                s[b] = r[a]
        stories.append(s)
    k["story_slots"] = stories
    return k


def import_json(j):
    if j.get("format") != "svr2010-save":
        sys.exit("that JSON wasn't made by svr_save.py export")
    if j.get("format_version", 0) > FORMAT_VERSION:
        sys.exit("that JSON is from a newer svr_save.py - grab the latest one")
    if j.get("format_version", 1) >= 8:
        j = _flatten_v8(j)
    size = int(j["file"]["save_size"])
    raw = bytearray(b"\xFF" * size)       # unwritten EEPROM is 0xFF
    raw[0:32] = MAGIC

    ver = j.get("format_version", 1)
    # the CRC fields get rewritten by fix_crcs(), but empty records keep theirs, so start from the JSON
    if ver < 7:
        raw[0x2B:0x34] = unblob(j["header_unknown"]["0x02B-0x033"], "header_unknown")
        raw[0x40:0x80] = unblob(j["header_unknown"]["0x040-0x07F"], "header_unknown")
        for n, c in enumerate(j["checksums"]["caw_slots_0x34"]):
            struct.pack_into("<I", raw, 0x34 + 4 * n, int(c, 16))
        raw[0x80:0x180] = unblob(j["options_block_0x080"], "options_block_0x080")
    else:
        raw[0x64:0x80] = unblob(j["header_unknown"]["0x064-0x07F"], "header_unknown")
        for n, c in enumerate(j["checksums"]["caw_records_0x34"]):
            struct.pack_into("<I", raw, 0x34 + 4 * n, int(c, 16))
        for n, c in enumerate(j["checksums"]["story_0x58"]):
            struct.pack_into("<I", raw, STORY_CRC + 4 * n, int(c, 16))
        progress_from_json(raw, j["progress"], "progress")

    for slot in j["caw_slots"]:
        n = slot["slot"]
        s = SLOT_BASE + n * SLOT_SIZE
        where = f"caw_slots[{n}]"
        if not slot["in_use"]:
            raw[0x28 + n] = slot.get("used_flag_byte", 0)
            if slot.get("raw"):
                b = unblob(slot["raw"], where)
                raw[s:s + len(b)] = b
            continue

        if s + SLOT_SIZE > size:
            sys.exit(f"{where}: save_size is too small to hold this slot")
        raw[0x28 + n] = 1
        raw[s:s + SLOT_SIZE] = caw_from_json(slot, j.get("format_version", 1), where)

    if "after_slots_0x600" in j:   # v1-v6 kept everything after the CAW slots as one blob
        b = unblob(j["after_slots_0x600"], "after_slots_0x600")
        raw[SLOTS_END:SLOTS_END + len(b)] = b
    if ver >= 7:
        for s in j["story_slots"]:
            story_from_json(raw, s, ver)
        for s in j["spare_caw_records"]:
            n = s["record"]
            raw[0x28 + n] = s["used_flag_byte"]
            b = unblob(s["raw"], f"spare_caw_records[{n}]")
            raw[rec_off(n):rec_off(n) + len(b)] = b
        if "after_story_0x13E0" in j:
            b = unblob(j["after_story_0x13E0"], "after_story_0x13E0")
            raw[STORY_END:STORY_END + len(b)] = b

    report_card_fixes(normalize_cards(raw))
    fix_crcs(raw)
    foot = j["file"].get("desmume_footer")
    return raw, foot.encode("latin-1") if foot else b""


CAW_FORMAT = "svr2010-caw"
CAW_COMPATIBLE = (6, 7, 8, 9, 10)  # CAW file versions --import-caw takes (the CAW layout is the same in 8-10)


def export_caw(raw, foot, slot, names=None):
    """one CAW slot (0-based) -> CAW JSON (the same fields as one entry of a full export's caw_slots)"""
    if raw[0x28 + slot] != 1:
        sys.exit(f"slot {slot + 1} is empty - nothing to export")
    return {
        "format": CAW_FORMAT,
        "format_version": FORMAT_VERSION,
        "help": CAW_HELP,
        "caw": caw_to_json(raw[rec_off(slot):rec_off(slot) + SLOT_SIZE], names),
    }


def import_caw(raw, foot, slot, mini, assume_yes=False):
    """put a CAW JSON into slot (0-based) of an existing save; returns (raw, foot).
    Only that record, its used byte and the checksums change."""
    if mini.get("format") != CAW_FORMAT:
        sys.exit("that JSON isn't a CAW from svr_save.py --export-caw")
    ver = mini.get("format_version")
    # the CAW layout is the same in 6-8 except the animal costume (v8 costume.animal, v6/v7 other_parts)
    if ver not in CAW_COMPATIBLE:
        sys.exit(f"that CAW file is format {ver}, this script reads {', '.join(map(str, CAW_COMPATIBLE))} - "
                 f"export it again with this svr_save.py")
    if raw[0x28 + slot] == 1:
        s = rec_off(slot)
        old = bytes(raw[s + F_NAME:s + F_NAME + NAME_BYTES]).decode("utf-16le").split("\0")[0]
        new = mini["caw"].get("name", "?")
        msg = f"slot {slot + 1} already has '{old}'. Overwrite it with '{new}'? [y/N] "
        if assume_yes:
            print(msg + "y (-y)")
        else:
            if not sys.stdin.isatty():
                sys.exit(f"slot {slot + 1} already has '{old}' - add -y to overwrite it")
            if input(msg).strip().lower() not in ("y", "yes"):
                sys.exit("left the save alone")
    rec = caw_from_json(mini["caw"], ver, "caw")
    raw = bytearray(raw)
    raw[rec_off(slot):rec_off(slot) + SLOT_SIZE] = rec
    raw[0x28 + slot] = 1
    fix_crcs(raw)
    return raw, foot


def card_spec(spec):
    """'all' / 'match' / 'arenas' / 'extras:20' / 'extras:1-25' -> [(category, index 0-based)]"""
    s = spec.strip().lower()
    if s == "all":
        return [(c, i) for c, (_, n, _, _) in CARD_CATS.items() for i in range(n)]
    if s in CARD_CATS:
        return [(s, i) for i in range(CARD_CATS[s][1])]
    if s in EXTRAS_GROUPS:
        return [("extras", i) for i in EXTRAS_GROUPS[s]]
    cat, _, rng = s.partition(":")
    if cat == "extras" and rng in EXTRAS_GROUPS:
        return [("extras", i) for i in EXTRAS_GROUPS[rng]]
    if cat not in CARD_CATS or not rng:
        sys.exit(f"'{spec}': use all, match, extras, profile, arenas, caw, moves, or CATEGORY:N / CATEGORY:N-M")
    lo, _, hi = rng.partition("-")
    try:
        lo, hi = int(lo), int(hi or lo)
    except ValueError:
        sys.exit(f"'{spec}': N has to be a number (the card's position in the in-game list)")
    n = CARD_CATS[cat][1]
    if not 1 <= lo <= hi <= n:
        sys.exit(f"'{spec}': {cat} cards go 1-{n}")
    return [(cat, i) for i in range(lo - 1, hi)]


def give_card(raw, cat, i, count, no_new):
    """like winning it: count set, and the first time also obtained + NEW.
    Extras / Profile: any count above 0 means obtained (count 1); 0 takes the card away."""
    c, ob, nw = card_get(raw, cat, i)
    if cat in PERMANENT_CARDS and count == 0:
        card_set(raw, cat, i, 0, False, False)
        return
    first = count > 0 and not ob
    card_set(raw, cat, i, *card_rules(cat, count, ob or count > 0, nw or (first and not no_new)))


def cards_cmd(raw, a):
    if not 0 <= a.count <= CARD_MAX:
        sys.exit(f"--count {a.count}: Match cards go 0-{CARD_MAX} (the game cuts anything higher to 99). "
                 f"Extras / Profile cards are always 1 when unlocked.")
    for spec in a.unlock:
        for cat, i in card_spec(spec):
            give_card(raw, cat, i, a.count, a.no_new)
    for item in a.card:
        spec, _, val = item.partition("=")
        if not val.strip().isdigit():
            sys.exit(f"--card {item}: write it as CATEGORY:N=COUNT, e.g. match:13=2")
        v = int(val)
        if v > CARD_MAX:
            sys.exit(f"--card {item}: Match cards go 0-{CARD_MAX} (the game cuts anything higher to 99)")
        for cat, i in card_spec(spec):
            give_card(raw, cat, i, v, a.no_new)
    for spec in a.lock:
        for cat, i in card_spec(spec):
            card_set(raw, cat, i, count=0, obtained=False, new=False)
    if a.clear_new:
        for cat, (_, n, _, _) in CARD_CATS.items():
            for i in range(n):
                card_set(raw, cat, i, new=False)
    report_card_fixes(normalize_cards(raw))


STORY_STAT_ARGS = (("power", F_POWER), ("sub", F_SUB), ("speed", F_SPEED), ("dur", F_DUR))


def story_card_spec(spec):
    """'all' / 'match' / 'profile' / 'match:3' / 'profile:1-5' -> [(category, index)] in the Story card set"""
    s = spec.strip().lower()
    if s == "all":
        return [(c, i) for c, (_, n, _, _) in STORY_CARDS.items() for i in range(n)]
    cat, _, rng = s.partition(":")
    if cat not in STORY_CARDS:
        sys.exit(f"'{spec}': the Story card set has match and profile cards only (Extras go to the main "
                 f"collection, use the cards command)")
    n = STORY_CARDS[cat][1]
    if not rng:
        return [(cat, i) for i in range(n)]
    lo, _, hi = rng.partition("-")
    try:
        lo, hi = int(lo), int(hi or lo)
    except ValueError:
        sys.exit(f"'{spec}': N has to be a number (the card's position in the in-game list)")
    if not 1 <= lo <= hi <= n:
        sys.exit(f"'{spec}': {cat} cards go 1-{n}")
    return [(cat, i) for i in range(lo - 1, hi)]


def story_give_card(p, cat, i, count, no_new):
    c, ob, nw = story_card_get(p, cat, i)
    if cat in PERMANENT_CARDS and count == 0:
        story_card_set(p, cat, i, 0, False, False)
        return
    first = count > 0 and not ob
    story_card_set(p, cat, i, *card_rules(cat, count, ob or count > 0, nw or (first and not no_new)))


def story_edits(a):
    return (a.money is not None or a.heal or a.health is not None or a.unlock or a.lock or a.card
            or a.clear_new or any(getattr(a, k) is not None for k, _ in STORY_STAT_ARGS))


def story_cmd(raw, a):
    """money, the Story CAW's 4 stats, main health and the Story card set - nothing else in the record"""
    used = story_slots_used(raw)
    if not used:
        sys.exit("no Story Mode save in this file")
    if a.slot is None:
        if len(used) > 1:
            sys.exit(f"pick a Story save with --slot ({', '.join(str(n + 1) for n in used)})")
        n = used[0]
    else:
        n = a.slot - 1
        if n not in used:
            sys.exit(f"Story save {a.slot} is empty (used: {', '.join(str(k + 1) for k in used) or 'none'})")
    off, cw = story_off(n), rec_off(STORY_CAW_FIRST + n)
    if a.money is not None:
        if not 0 <= a.money <= 0xFFFFFFFF:
            sys.exit("--money has to fit in 32 bits")
        struct.pack_into("<I", raw, off + S_MONEY, a.money)
    for arg, f in STORY_STAT_ARGS:
        v = getattr(a, arg)
        if v is not None:
            if not 0 <= v <= 10 and not ALLOW_OUT_OF_RANGE:
                sys.exit(f"--{arg}: stats go 0-10")
            raw[cw + f] = v & 0xFF
    full = (100 + 10 * raw[cw + F_DUR]) & 0xFF
    if a.heal:
        raw[off + S_HEALTH] = full
    if a.health is not None:
        if not 0 <= a.health <= full and not ALLOW_OUT_OF_RANGE:
            sys.exit(f"--health goes 0-{full} (100 + 10 x Durability {raw[cw + F_DUR]})")
        raw[off + S_HEALTH] = a.health & 0xFF
    if raw[off + S_HEALTH] > full:
        print(f"note: main health {raw[off + S_HEALTH]} is above full ({full}) - lowered Durability? "
              f"Add --heal to set it to full")
    if not 0 <= a.count <= CARD_MAX:
        sys.exit(f"--count {a.count}: Match cards go 0-{CARD_MAX}")
    p = raw[off:off + STORY_SIZE]
    for spec in a.unlock:
        for cat, i in story_card_spec(spec):
            story_give_card(p, cat, i, a.count, a.no_new)
    for item in a.card:
        spec, _, val = item.partition("=")
        if not val.strip().isdigit() or int(val) > CARD_MAX:
            sys.exit(f"--card {item}: write it as match:N=COUNT (0-{CARD_MAX}) or profile:N=1 / 0")
        for cat, i in story_card_spec(spec):
            story_give_card(p, cat, i, int(val), a.no_new)
    for spec in a.lock:
        for cat, i in story_card_spec(spec):
            story_card_set(p, cat, i, 0, False, False)
    if a.clear_new:
        for cat, i in story_card_spec("all"):
            c, o, _ = story_card_get(p, cat, i)
            story_card_set(p, cat, i, c, o, False)
    raw[off:off + STORY_SIZE] = p


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # let people type --export / --import as well as plain export / import
    if len(sys.argv) > 1 and sys.argv[1] in ("--export", "--import"):
        sys.argv[1] = sys.argv[1][2:]
    # --export-caw N / --import-caw N: turn them into a command + slot so the rest of argv stays the same
    caw_cmd = caw_slot = None
    for flag in ("--export-caw", "--import-caw"):
        if flag in sys.argv:
            i = sys.argv.index(flag)
            if i + 1 >= len(sys.argv) or not sys.argv[i + 1].isdigit():
                sys.exit(f"{flag} needs a slot number 1-{SLOT_COUNT} (or use {flag[2:]} with --slot N)")
            caw_cmd, caw_slot = flag[2:], int(sys.argv[i + 1])
            del sys.argv[i:i + 2]
            sys.argv.insert(1, caw_cmd)
    ap.add_argument("cmd", choices=["show", "set", "fix", "export", "import", "export-caw", "import-caw",
                                    "cards", "story"])
    ap.add_argument("save")
    ap.add_argument("--caw", help="(--import-caw) the CAW JSON made by --export-caw")
    ap.add_argument("-y", "--yes", action="store_true", help="(--import-caw) overwrite an existing CAW without asking")
    ap.add_argument("-o", "--out")
    ap.add_argument("--slot", type=int, help="(set, export-caw, import-caw) Original 1-3; (story) Story save 1-3")
    ap.add_argument("--unlock", action="append", default=[], metavar="GROUP|CAT:N[-M]",
                    help="(cards) all, match, extras, profile, arenas, caw, moves, or e.g. extras:1-25; "
                         "(story) all, match, profile, e.g. match:3")
    ap.add_argument("--lock", action="append", default=[], metavar="GROUP|CAT:N[-M]",
                    help="(cards) take cards away: count 0, not obtained, not NEW")
    ap.add_argument("--card", action="append", default=[], metavar="CAT:N=COUNT",
                    help="(cards) set one card's count, e.g. match:13=2 (N = position in the in-game list)")
    ap.add_argument("--count", type=int, default=1,
                    help="(cards) count for --unlock (default 1; Match 0-99, Extras / Profile are always 1)")
    ap.add_argument("--clear-new", action="store_true", help="(cards) remove every NEW tag")
    ap.add_argument("--no-new", action="store_true", help="(cards) don't tag newly unlocked cards NEW")
    ap.add_argument("--money", type=int, help="(story) money")
    ap.add_argument("--heal", action="store_true", help="(story) main health back to full (100 + 10 x Durability)")
    ap.add_argument("--health", type=int, help="(story) main health, 0 to 100 + 10 x Durability")
    for a in ("power", "sub", "speed", "dur", "entrance"):
        ap.add_argument("--" + a, type=int)
    ap.add_argument("--brand", choices=["RAW", "SD", "ECW"])
    ap.add_argument("--name")
    ap.add_argument("--music", type=int)
    ap.add_argument("--move", action="append", default=[], metavar="SLOT=XXnnn")
    ap.add_argument("--motion", help="msg_motion.msg from the ROM, for move/entrance names")
    ap.add_argument("--tables", metavar="DIR", help="folder with svr_tables.py's CSVs (moves.csv) for names; "
                    "found on its own next to this script, in the current folder or a subfolder")
    ap.add_argument("--allow-out-of-range", action="store_true",
                    help="let stats go above 10 on import (for testing what the game does)")
    a = ap.parse_args()
    global ALLOW_OUT_OF_RANGE
    ALLOW_OUT_OF_RANGE = a.allow_out_of_range

    names = None
    if a.motion and MOVESET:
        names = [r[1] for r in read_msg(a.motion)]
    elif a.cmd in ("show", "export", "export-caw", "import", "import-caw", "set"):
        d = find_tables(a.tables)
        if d:
            names = load_names(d)
            if names and not MOVESET:
                print(f"note: moves.csv found but svr_tables.py couldn't be loaded ({TABLES_ERROR}) - moves stay "
                      f"as numbers, entrance / music names still shown", file=sys.stderr)
            elif names:
                print(f"names from {os.path.join(os.path.relpath(d), 'moves.csv')}", file=sys.stderr)
        else:
            print("note: no moves.csv found (run svr_tables.py dump, put the CSVs next to this script or use "
                  "--tables DIR) - move / entrance names left out", file=sys.stderr)
    if a.cmd == "import":
        if not a.out:
            sys.exit("give -o the save file to write")
        with open(a.save, encoding="utf-8") as f:
            raw, foot = import_json(json.load(f))
        if os.path.exists(a.out) and os.path.samefile(a.out, a.save):
            sys.exit("pick a different -o name")
        open(a.out, "wb").write(bytes(raw) + foot)
        print(f"wrote {a.out}")
        show(raw, names)
        return

    if a.cmd in ("export-caw", "import-caw"):
        caw_slot = caw_slot if caw_slot is not None else a.slot
        if caw_slot is None:
            sys.exit(f"which slot? --{a.cmd} N or --slot N (1-{SLOT_COUNT}, like Original 1-3)")
        if not 1 <= caw_slot <= SLOT_COUNT:
            sys.exit(f"slot goes 1-{SLOT_COUNT} (Original 1-3 in game)")
        raw, foot = load(a.save)
        if a.cmd == "export-caw":
            mini = export_caw(raw, foot, caw_slot - 1, names)
            out = a.out or f"{os.path.splitext(a.save)[0]}_caw{caw_slot}.json"
            with open(out, "w", encoding="utf-8") as f:
                dump_json(mini, f)
            print(f"wrote {out} ('{mini['caw']['name']}' from slot {caw_slot})")
            return
        if not a.caw:
            sys.exit("give --caw the CAW JSON to put in (made with --export-caw)")
        with open(a.caw, encoding="utf-8") as f:
            mini = json.load(f)
        out = a.out or f"{os.path.splitext(a.save)[0]}_new{os.path.splitext(a.save)[1]}"
        if os.path.exists(out) and os.path.samefile(out, a.save):
            sys.exit("give -o a NEW file name, we never overwrite your save")
        raw, foot = import_caw(raw, foot, caw_slot - 1, mini, a.yes)
        open(out, "wb").write(bytes(raw) + foot)
        print(f"wrote {out} ('{mini['caw'].get('name')}' in slot {caw_slot})")
        show(raw, names)
        return

    raw, foot = load(a.save)
    if a.cmd == "export":
        out = a.out or os.path.splitext(a.save)[0] + ".json"
        with open(out, "w", encoding="utf-8") as f:
            dump_json(export_json(raw, foot, names), f)
        print(f"wrote {out}")
        return
    if a.cmd == "show":
        show(raw, names)
        return
    if a.cmd == "cards" and not (a.unlock or a.lock or a.card or a.clear_new):
        show_cards(raw, full=True)
        return
    if a.cmd == "story" and not story_edits(a):
        show_story(raw)
        return
    if not a.out or a.out == a.save:
        sys.exit("give -o a NEW file name, we never overwrite your save")

    if a.cmd == "cards":
        cards_cmd(raw, a)
    elif a.cmd == "story":
        story_cmd(raw, a)
    if a.cmd == "set":
        if a.slot is None:
            a.slot = 1
        if not 1 <= a.slot <= SLOT_COUNT:
            sys.exit(f"--slot goes 1-{SLOT_COUNT} (Original 1-3; it used to be 0-2 for set)")
        n = a.slot - 1
        s = SLOT_BASE + n * SLOT_SIZE
        if raw[0x28 + n] != 1:
            sys.exit(f"Original {a.slot} is empty - make a CAW in game first")
        for arg, off in (("power", F_POWER), ("sub", F_SUB), ("speed", F_SPEED),
                         ("dur", F_DUR), ("entrance", F_ENTRANCE), ("music", F_MUSIC)):
            v = getattr(a, arg)
            if v is not None:
                raw[s + off] = v & 0xFF
        if a.brand:
            raw[s + F_BRAND] = BRANDS[a.brand]
        if a.name:
            enc = a.name.encode("utf-16le")[:20]          # play it safe: 10 chars max
            raw[s + F_NAME:s + F_NAME + 22] = enc.ljust(22, b"\0")
        for m in a.move:
            if not MOVESET:
                sys.exit("--move needs svr_tables.py next to this script")
            label, _, val = m.partition("=")
            idx, v = parse_move(label, val)
            struct.pack_into("<H", raw, s + F_MOVES + 2 * idx, v)

    fix_crcs(raw)
    open(a.out, "wb").write(bytes(raw) + foot)
    print(f"wrote {a.out}")
    show(raw, names)


if __name__ == "__main__":
    main()
