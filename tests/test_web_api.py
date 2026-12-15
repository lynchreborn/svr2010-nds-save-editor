"""Tests for web/py/web_api.py (the web editor's Python side), run in normal CPython.
Save tests need sample saves in tests/samples or SVR_SAMPLES, like test_backend.py."""
import base64
import glob
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web", "py"))
import web_api as W  # noqa: E402

SAMPLES = os.environ.get("SVR_SAMPLES", os.path.join(ROOT, "tests", "samples"))
FILES = sorted(glob.glob(os.path.join(SAMPLES, "*.dsv")) + glob.glob(os.path.join(SAMPLES, "*.sav")))
CAS = sorted(glob.glob(os.path.join(ROOT, "cas_samples", "*.cas")))


def call(fn, **args):
    out = json.loads(W.dispatch(fn, json.dumps(args)))
    if "error" in out:
        raise AssertionError(out["error"] + out.get("crash", ""))
    return out["ok"]


def call_err(fn, **args):
    return json.loads(W.dispatch(fn, json.dumps(args))).get("error")


def b64(data):
    return base64.b64encode(data).decode()


def read(p):
    with open(p, "rb") as f:
        return f.read()


class Init(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = call("init", root=ROOT)

    def test_catalog(self):
        cat = self.res["catalog"]
        self.assertEqual(len(cat["wrestlers"]), 31)
        self.assertEqual([h["field"] for h in cat["head"]][0], "face")
        self.assertFalse(cat["head"][0]["colour"])
        self.assertEqual(cat["upper_areas"][0]["area"], "top")
        self.assertEqual(cat["upper_areas"][0]["slots"][0]["kind"], "top")
        self.assertTrue(cat["moveset"])
        self.assertIn("1", json.loads(json.dumps(cat))["moves"])
        self.assertEqual(self.res["info"]["format_version"], W.S.FORMAT_VERSION)
        json.dumps(cat)                                      # all JSON-safe

    def test_bad_calls(self):
        self.assertIn("No save is open", call_err("validate", model={}) or "No save is open")
        self.assertIn("doesn't look like", call_err("open", name="x.sav", data_b64=b64(b"hello" * 20)))
        self.assertIn("empty", call_err("open", name="x.sav", data_b64=""))
        self.assertTrue(call_err("nope"))

    @unittest.skipUnless(CAS, "no cas_samples")
    def test_cas_import_export(self):
        for p in CAS:
            r = call("caw_import", name=os.path.basename(p), data_b64=b64(read(p)))
            caw = r["caw"]
            out = call("caw_export", caw=caw, fmt="cas")
            self.assertEqual(base64.b64decode(out["data"]), read(p), p)
            js = call("caw_export", caw=caw, fmt="json")
            back = call("caw_import", name="x.json", data_b64=js["data"])
            self.assertEqual(back["caw"]["name"], caw["name"])
        self.assertIn("384 bytes", call_err("caw_import", name="bad.cas", data_b64=b64(b"\0" * 10)))


@unittest.skipUnless(FILES, "no sample saves")
class Saves(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        call("init", root=ROOT)

    def test_roundtrip_both_formats(self):
        for f in FILES:
            data = read(f)
            st = call("open", name=os.path.basename(f), data_b64=b64(data))
            self.assertTrue(st["crc_ok"])
            out = call("save", model=st["model"], fmt=st["kind"], name="a." + st["kind"])
            self.assertEqual(base64.b64decode(out["data"]), data, f)
            sav = base64.b64decode(call("save", model=st["model"], fmt="sav", name="a.sav")["data"])
            self.assertEqual(len(sav), 0x2000)
            self.assertEqual(sav, data[:0x2000])

    def test_edit_and_errors(self):
        st = call("open", name="s.dsv", data_b64=b64(read(FILES[0])))
        m = st["model"]
        m["progress"]["record_table"]["easy"]["wins"] = 42
        out = call("save", model=m, fmt="dsv", name="s.dsv")
        self.assertEqual(out["state"]["model"]["progress"]["record_table"]["easy"]["wins"], 42)
        m = out["state"]["model"]
        m["progress"]["record_table"]["easy"]["wins"] = 400
        err = call_err("validate", model=m)
        self.assertTrue(err)
        self.assertNotIn("allow-out-of-range", err)

    def test_story_helpers(self):
        for f in FILES:
            st = call("open", name="s.dsv", data_b64=b64(read(f)))
            sm = call("summary", model=st["model"])
            self.assertEqual(len(sm["stories"]), 3)
            for s in st["model"]["story_slots"]:
                if s.get("in_use"):
                    info = call("story_info", slot=s)
                    self.assertIn("week", info)
                    c = call("condition", health=s["progress"]["health"], other_health=info["other_health"],
                             durability=s["progress"]["stats"]["durability"])
                    self.assertIn("icon", c)


if __name__ == "__main__":
    unittest.main()
