"""Runs the real UI code against a tkinter stand-in (tests/tkstub): opens each sample, builds every page and
tab, and checks that (1) applying the untouched widgets gives back the exact same file, and (2) edits made
through the widgets end up in the right bytes. Needs sample saves like test_backend.py.
"""
import glob
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "tkstub"))     # the stand-in wins over a real tkinter
sys.path.insert(1, ROOT)
os.environ.setdefault("APPDATA", tempfile.mkdtemp())

import tkinter as tk  # noqa: E402
from tkinter import filedialog, messagebox  # noqa: E402

assert getattr(tk, "AFTER", None) is not None, "the tkinter stub wasn't picked up"

from svr_editor import app as A  # noqa: E402
from svr_editor import backend as B  # noqa: E402
from svr_editor.widgets import LazyNotebook  # noqa: E402
from svr_editor.pages.caw import CawSlotView  # noqa: E402

SAMPLES = os.environ.get("SVR_SAMPLES", os.path.join(HERE, "samples"))
FILES = sorted(glob.glob(os.path.join(SAMPLES, "*.dsv")) + glob.glob(os.path.join(SAMPLES, "*.sav")))


def walk(w):
    yield w
    for c in getattr(w, "children", []):
        yield from walk(c)


def build_everything(app):
    for key, _, _ in A.PAGES:
        app.show_page(key)
    for _ in range(6):                               # tabs inside tabs
        for w in list(walk(app.root)):
            if isinstance(w, LazyNotebook):
                w.build_all()


def find(app, cls):
    return [w for w in walk(app.root) if isinstance(w, cls)]


def read(p):
    with open(p, "rb") as f:
        return f.read()


@unittest.skipUnless(FILES, "no sample saves")
class UI(unittest.TestCase):
    def setUp(self):
        messagebox.LOG.clear()
        self.root = tk.Tk()
        self.app = A.App(self.root, check_updates=False)
        self.tmp = tempfile.mkdtemp()

    def errors(self):
        return [m for m in messagebox.LOG if m[0] == "showerror"]

    def test_untouched_roundtrip(self):
        for f in FILES:
            self.app.open_file(f)
            self.assertEqual(self.errors(), [], f)
            build_everything(self.app)
            self.assertFalse(self.app.dirty, f"{f}: building the pages marked the file as changed")
            self.app.apply_all()
            data, _, _, _ = self.app.doc.file_bytes(self.app.doc.kind)
            self.assertEqual(data, read(f), f"{f}: UI round trip changed bytes")

    def test_widget_edits(self):
        f = FILES[-1]
        app = self.app
        app.open_file(f)
        build_everything(app)
        S = B.S
        # Main: record
        app.pages["main"].fields[("hard", "wins")].set(42)
        self.assertTrue(app.dirty)
        # Cards: match card 3 count 5, extras 11 obtained + NEW
        cards = app.pages["cards"]
        cards.rows["match"][2].count.set(5)
        cards.rows["match"][2]._count_changed(5)
        ex = cards.rows["extras"][10]
        ex.new.set(True)
        ex._new_changed()
        # CAW: first used original - name, power, finisher, hair, a part with the paint/item filter
        view = next(v for v in find(app, CawSlotView) if v.kind == "original" and v.editor)
        slot = view.n
        rows = view.editor.part_rows
        hair = next(r for r in rows if r.field == "hair")
        hair.c1.select(5)
        part = next(r for r in rows if r.kind == "part" and r.t == 31)       # right knee part 1
        part.c1.select(1)                                                       # Knee Pad 01
        app.apply_all()
        caw = app.doc.model["caw_slots"][slot]
        caw["stats"]["power"] = 9
        caw["moves"]["finisher_inside"] = "FG362"
        raw, foot, notes = app.doc.build()
        r = bytearray(raw)
        self.assertTrue(all(ok for _, ok in S.check(r)))
        self.assertEqual(r[S.RECORDS_AT + 6], 42)
        self.assertEqual(S.card_get(r, "match", 2), (5, True, False))
        self.assertEqual(S.card_get(r, "extras", 10)[1:], (True, True))
        off = S.rec_off(slot)
        self.assertEqual(r[off + S.F_POWER], 9)
        hair_v = struct.unpack_from("<I", r, off + S.F_PARTS + 4 * 53)[0] & 0x3FFF
        self.assertEqual(hair_v, S.HEAD_MENUS["hair"][2][5])
        knee = struct.unpack_from("<I", r, off + S.F_PARTS + 4 * 31)[0] & 0x3FFF
        self.assertEqual(knee, 0x0095)
        # the other knee slot now only offers paints (the game's filter)
        other = next(x for x in rows if x.kind == "part" and x.t == 32)
        offered = [k for k in other.c1.keys() if k]
        self.assertTrue(all(other.entries[k][2] == "paint" for k in offered if isinstance(k, int)
                            and k != other.c1.get()))

    def test_story_edits_and_save_formats(self):
        app = self.app
        f = next((x for x in FILES if any(s["in_use"] for s in B.SaveDocument.open(x, None).model["story_slots"])),
                 None)
        if not f:
            self.skipTest("no story save")
        app.open_file(f)
        build_everything(app)
        from svr_editor.pages.story import StorySlotView
        v = next(x for x in find(app, StorySlotView) if x.prog_apply)
        v.money.set(77777)
        v.stats["durability"].set(0)            # health has to follow (full = 100)
        self.assertLessEqual(v.health.get(), 100)
        app.apply_all()
        p = app.doc.model["story_slots"][v.n]["progress"]
        self.assertEqual(p["money"], 77777)
        out_sav = os.path.join(self.tmp, "x.sav")
        filedialog.NEXT.append(out_sav)
        self.assertTrue(app.save(as_=True), messagebox.LOG)
        self.assertEqual(len(read(out_sav)), B.SAVE_SIZE)
        r = bytearray(read(out_sav))
        self.assertEqual(struct.unpack_from("<I", r, B.S.story_off(v.n) + B.S.S_MONEY)[0], 77777)
        self.assertTrue(all(ok for _, ok in B.S.check(r)))
        self.assertFalse(app.dirty)
        # and back to .dsv with a generated footer; first overwrite makes a backup
        out_dsv = os.path.join(self.tmp, "x.dsv")
        filedialog.NEXT.append(out_dsv)
        self.assertTrue(app.save(as_=True))
        d = read(out_dsv)
        self.assertEqual(d[:B.SAVE_SIZE], read(out_sav))
        self.assertTrue(d.endswith(B.DSV_COOKIE))
        app.save()                                  # overwrite the same file: backup appears
        self.assertTrue(os.path.exists(out_dsv + ".bak"))

    def test_caw_import_export(self):
        app = self.app
        app.open_file(FILES[0])
        build_everything(app)
        view = next(v for v in find(app, CawSlotView) if v.kind == "original" and v.editor)
        p = os.path.join(self.tmp, "me.cas")
        filedialog.NEXT.append(p)
        view.export_caw()
        self.assertEqual(len(read(p)), B.S.SLOT_SIZE)
        empty = next((v for v in find(app, CawSlotView) if v.kind == "original" and not v.editor), None)
        if empty:
            filedialog.NEXT.append(p)
            empty.import_caw()
            self.assertTrue(app.doc.model["caw_slots"][empty.n]["in_use"])
            raw, _, _ = app.doc.build()
            a, b = B.S.rec_off(view.n), B.S.rec_off(empty.n)
            self.assertEqual(raw[a:a + B.S.SLOT_SIZE], raw[b:b + B.S.SLOT_SIZE])
            self.assertEqual(raw[0x28 + empty.n], 1)
        self.assertEqual(self.errors(), [])

    def test_bad_value_blocks_save(self):
        app = self.app
        app.open_file(FILES[0])
        build_everything(app)
        slot = next(s for s in app.doc.model["caw_slots"] if s["in_use"])
        before = read(FILES[0])
        # a value the widgets can't produce, injected straight into the model
        app.pages.pop("caws").destroy()
        slot["stats"]["power"] = 15
        app.dirty = True
        self.assertFalse(app.save())
        self.assertEqual(read(FILES[0]), before)
        self.assertTrue(self.errors())


if __name__ == "__main__":
    unittest.main()


class Smoke(unittest.TestCase):
    """runs without sample saves (CI): the window, welcome screen and About page build"""

    def test_window_without_a_file(self):
        messagebox.LOG.clear()
        app = A.App(tk.Tk(), check_updates=False)
        app.show_page("about")
        app.show_page("cards")                 # no file: falls back to the welcome screen
        self.assertEqual(app.current, "main")
        self.assertFalse(app.save())
        self.assertEqual([m for m in messagebox.LOG if m[0] == "showerror"], [])

    def test_bad_file_message(self):
        messagebox.LOG.clear()
        app = A.App(tk.Tk(), check_updates=False)
        p = os.path.join(tempfile.mkdtemp(), "nope.sav")
        with open(p, "wb") as f:
            f.write(b"\xFF" * 8192)
        app.open_file(p)
        self.assertIsNone(app.doc)
        self.assertIn("blank", messagebox.LOG[-1][2])
