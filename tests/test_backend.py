"""Backend tests. Needs sample saves (not in the repo): put .dsv / .sav files in tests/samples/ or point
SVR_SAMPLES at a folder. Run:  python -m unittest discover tests
"""
import glob
import os
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from svr_editor import backend as B  # noqa: E402

B.load_library(os.path.join(ROOT, "lib"))
S = B.S
NAMES, _ = B.load_names()
def write(p, data):
    with open(p, "wb") as f:
        f.write(data)


def read(p):
    with open(p, "rb") as f:
        return f.read()


SAMPLES = os.environ.get("SVR_SAMPLES", os.path.join(ROOT, "tests", "samples"))
FILES = sorted(glob.glob(os.path.join(SAMPLES, "*.dsv")) + glob.glob(os.path.join(SAMPLES, "*.sav")))


@unittest.skipUnless(FILES, "no sample saves in tests/samples (or SVR_SAMPLES)")
class Backend(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def out(self, name):
        return os.path.join(self.tmp, name)

    def test_roundtrip(self):
        for f in FILES:
            doc = B.SaveDocument.open(f, NAMES)
            self.assertTrue(doc.crc_ok, f)
            data, _, _, _ = doc.file_bytes(doc.kind)
            self.assertEqual(data, read(f), f)
            self.assertFalse(doc.is_modified())

    def test_sav_dsv_conversion(self):
        f = FILES[0]
        doc = B.SaveDocument.open(f, NAMES)
        doc.write(self.out("a.sav"), "sav")
        self.assertEqual(os.path.getsize(self.out("a.sav")), B.SAVE_SIZE)
        doc2 = B.SaveDocument.open(self.out("a.sav"), NAMES)
        self.assertEqual(doc2.kind, "sav")
        doc2.write(self.out("b.dsv"), "dsv")
        d = read(self.out("b.dsv"))
        self.assertEqual(len(d), B.SAVE_SIZE + 122)
        self.assertTrue(d[B.SAVE_SIZE:].startswith(B.DSV_TEXT) and d.endswith(B.DSV_COOKIE))
        self.assertEqual(len(B.default_footer()), 122)
        self.assertEqual(d[:B.SAVE_SIZE], read(f)[:B.SAVE_SIZE])

    def test_edits_land(self):
        f = FILES[-1]
        doc = B.SaveDocument.open(f, NAMES)
        m = doc.model
        m["progress"]["record_table"]["hard"]["wins"] = 42
        m["progress"]["cards"]["match"]["03 Instant Get Up"] = {"count": 7, "obtained": True, "new": True}
        slot = next(s for s in m["caw_slots"] if s["in_use"])
        slot["stats"]["power"] = 10
        slot["name"] = "TESTER"
        slot["moves"]["finisher_inside"] = "FG362"
        story = next((s for s in m["story_slots"] if s["in_use"]), None)
        if story:
            story["progress"]["money"] = 123456
        raw, foot, notes = doc.build()
        r = bytearray(raw)
        self.assertTrue(all(ok for _, ok in S.check(r)))
        self.assertEqual(r[S.RECORDS_AT + 6], 42)
        self.assertEqual(S.card_get(r, "match", 2), (7, True, True))
        off = S.rec_off(slot["slot"] - 1)
        self.assertEqual(r[off + S.F_POWER], 10)
        self.assertEqual(struct.unpack_from("<H", r, off + S.F_MOVES + 26 * 2)[0], (362 << 4) | 4)
        if story:
            self.assertEqual(struct.unpack_from("<I", r, S.story_off(story["slot"] - 1) + S.S_MONEY)[0], 123456)

    def test_bad_value_message(self):
        doc = B.SaveDocument.open(FILES[0], NAMES)
        slot = next(s for s in doc.model["caw_slots"] if s["in_use"])
        slot["stats"]["power"] = 12
        with self.assertRaises(B.SvrError) as e:
            doc.build()
        self.assertIn("Created Superstar", str(e.exception))
        self.assertNotIn("allow-out-of-range", str(e.exception))

    def test_story_health_above_full(self):
        for f in FILES:
            doc = B.SaveDocument.open(f, NAMES)
            st = next((s for s in doc.model["story_slots"] if s["in_use"]), None)
            if st:
                st["progress"]["health"] = 250
                with self.assertRaises(B.SvrError):
                    doc.build()
                return

    def test_caw_export_import(self):
        for f in FILES:
            doc = B.SaveDocument.open(f, NAMES)
            for s in doc.model["caw_slots"]:
                if not s["in_use"]:
                    continue
                rec, _ = B.caw_record(s)
                self.assertEqual(rec, bytes(read(f)[S.rec_off(s["slot"] - 1):][:S.SLOT_SIZE]))
                for ext in (".cas", ".json"):
                    p = self.out("c" + ext)
                    B.export_caw(s, p, NAMES)
                    caw, _ = B.read_caw_file(p, NAMES)
                    self.assertEqual(B.caw_record(caw)[0], rec, ext)

    def test_bad_cas(self):
        p = self.out("bad.cas")
        write(p, b"\0" * 100)
        with self.assertRaises(B.SvrError):
            B.read_caw_file(p, NAMES)
        write(p, b"\x01\x05" + b"\0" * (S.SLOT_SIZE - 2))
        with self.assertRaises(B.SvrError) as e:
            B.read_caw_file(p, NAMES)
        self.assertIn("brand", str(e.exception))

    def test_not_a_save(self):
        p = self.out("x.dsv")
        write(p, b"hello" * 100)
        with self.assertRaises(B.SvrError):
            B.SaveDocument.open(p, NAMES)

    def test_options_and_summary(self):
        o = B.Options(NAMES)
        self.assertEqual(len(o.wrestler_items()), 31)
        self.assertEqual(len(o.move_items(None)), sum(c[2] for c in S.MOVE_CATS.values()))
        self.assertIn("Extras 29", dict(o.head_items("face_paint"))[55])
        self.assertEqual(B.extras_number("b101"), 37)
        for f in FILES:
            sm = B.summary(B.SaveDocument.open(f, NAMES).model)
            self.assertEqual(len(sm["caws"]), 3)
            self.assertEqual(sm["cards"]["extras"][1], 110)


if __name__ == "__main__":
    unittest.main()


class NoSamples(unittest.TestCase):
    def test_library_and_options(self):
        self.assertGreaterEqual(S.FORMAT_VERSION, B.MIN_FORMAT_VERSION)
        self.assertIsNotNone(S.MOVESET)
        o = B.Options(NAMES)
        for t in S.ATTIRE_AREAS:
            self.assertTrue(o.part_entries(t) if S.ATTIRE_AREAS[t][1] != "base" else o.base_items(t))
        self.assertEqual(o.wrestler_items()[30][1].split()[-1], "Original")
        self.assertEqual(B.humanize("caw_slots[0].stats.power = 12: x"), "Created Superstar 1 > stats > power = 12: x")

    def test_footer_and_versions(self):
        from svr_editor import updater
        self.assertEqual(len(B.default_footer()), 122)
        self.assertTrue(updater.is_newer("v0.2.0", "0.1.9"))
        self.assertFalse(updater.is_newer("v0.1.0", "0.1.0"))
