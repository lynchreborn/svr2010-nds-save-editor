"""Browser tests for the web editor (web/). Drives the real page in headless Chrome through Playwright, with the
save engine answered by tests/web_bridge.py (CPython) instead of Pyodide.

Needs: pip install playwright, a Chrome/Chromium (PLAYWRIGHT_CHROME=path, or `playwright install chromium`),
and sample saves in tests/samples or SVR_SAMPLES. Skips cleanly without them.
"""
import base64
import glob
import json
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
SAMPLES = os.environ.get("SVR_SAMPLES", os.path.join(ROOT, "tests", "samples"))
FILES = sorted(glob.glob(os.path.join(SAMPLES, "*.dsv")) + glob.glob(os.path.join(SAMPLES, "*.sav")))
# the richest sample (3 Created Superstars, 3 Story saves) for the editing tests
FULL = next((f for f in FILES if "WWE SmackDown" in os.path.basename(f)), FILES[-1] if FILES else None)
CAS = sorted(glob.glob(os.path.join(ROOT, "cas_samples", "*.cas")))
CHROME = os.environ.get("PLAYWRIGHT_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")

try:
    from playwright.sync_api import sync_playwright
except ImportError:                     # pragma: no cover
    sync_playwright = None


def read(p):
    with open(p, "rb") as f:
        return f.read()


@unittest.skipUnless(sync_playwright and FILES, "needs playwright and sample saves")
class WebUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import web_bridge
        import web_api
        cls.api = web_api
        cls.srv = web_bridge.serve()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/web/?engine=bridge"
        cls.pw = sync_playwright().start()
        kw = {"executable_path": CHROME} if CHROME else {}
        cls.browser = cls.pw.chromium.launch(args=["--no-sandbox"], **kw)
        cls.tmp = os.path.join(ROOT, "tests", "_web_tmp")
        os.makedirs(cls.tmp, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.srv.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ------------------------------------------------------------------------------------------ helpers
    def page(self, phone=False):
        vp = {"width": 390, "height": 844} if phone else {"width": 1240, "height": 820}
        ctx = self.browser.new_context(viewport=vp, accept_downloads=True, has_touch=phone, is_mobile=phone)
        # no File System Access API: test the upload / download path every browser has
        ctx.add_init_script("delete window.showOpenFilePicker; delete window.showSaveFilePicker;")
        pg = ctx.new_page()
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" else None)
        pg.goto(self.url)
        pg.wait_for_selector(".loading", state="detached", timeout=20000)
        self.addCleanup(ctx.close)
        pg.phone = phone
        return pg

    def nav(self, pg, title):
        if pg.phone:
            pg.click(".menu-btn")
        pg.click(f".nav button:has-text('{title}')")

    def open(self, pg, path):
        with pg.expect_file_chooser() as fc:
            pg.click(".actions .btn:has-text('Open...')")
        fc.value.set_files(path)
        pg.wait_for_function("window.svrApp.doc && document.querySelector('.page:not([hidden])')")
        pg.wait_for_selector("text=Save file")

    def model(self, pg):
        return pg.evaluate("window.svrApp.doc.model")

    def save_as(self, pg, fmt, name="out"):
        pg.click(".actions .btn:has-text('Save As...')")
        pg.fill(".modal input[type=text]", name)
        pg.select_option(".modal select", fmt)
        with pg.expect_download() as dl:
            pg.click(".modal .btn:has-text('Download')")
        p = os.path.join(self.tmp, dl.value.suggested_filename)
        dl.value.save_as(p)
        self.assertEqual(dl.value.suggested_filename, f"{name}.{fmt}")
        return read(p)

    def save(self, pg):
        with pg.expect_download() as dl:
            pg.click(".actions .btn:has-text('Save'):not(:has-text('As'))")
        p = os.path.join(self.tmp, "save_" + dl.value.suggested_filename)
        dl.value.save_as(p)
        return read(p)

    def open_every_tab(self, pg):
        """click every tab of every tab set, depth first (builds everything, like a user visiting it all)"""
        return pg.evaluate("""async () => {
            const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
            let n = 0;
            async function visit(tabsEl) {
              const bar = tabsEl.querySelector(':scope > .tabbar');
              const panels = tabsEl.querySelector(':scope > .tabpanels');
              const buttons = [...bar.children];
              for (let i = 0; i < buttons.length; i++) {
                buttons[i].click(); n++;
                await sleep(30);
                const panel = panels.children[i];
                for (const inner of panel.querySelectorAll('.tabs')) {
                  if (inner.parentElement.closest('.tabs') === tabsEl) await visit(inner);
                }
              }
              buttons[0].click();
            }
            const page = document.querySelector('.page:not([hidden])');
            for (const t of page.querySelectorAll('.tabs')) {
              if (!t.parentElement.closest('.tabs')) await visit(t);
            }
            await sleep(100);
            return n;
        }""")

    def decode(self, data):
        """what the save the page wrote contains (re-read by the real backend)"""
        st = json.loads(self.api.dispatch("open", json.dumps({"name": "x.dsv", "data_b64": base64.b64encode(data).decode()})))
        self.assertIn("ok", st, st)
        return st["ok"]["model"]

    # ------------------------------------------------------------------------------------------ tests
    def test_roundtrip_every_page_every_sample(self):
        pg = self.page()
        for f in FILES:
            original = read(f)
            self.open(pg, f)
            for title in ("Cards (Main)", "Created Superstars", "Story Mode", "Main", "About & Settings"):
                self.nav(pg, title)
                self.assertGreater(self.open_every_tab(pg), -1)
            pg.wait_for_timeout(300)
            self.assertFalse(pg.evaluate("window.svrApp.dirty"), "visiting pages must not change the save")
            if f.lower().endswith(".dsv"):
                self.assertEqual(self.save_as(pg, "dsv"), original, f)
            self.assertEqual(self.save_as(pg, "sav"), original[:0x2000], f)
        self.assertEqual(pg.errors, [])

    def test_edits_land_in_the_file(self):
        pg = self.page()
        self.open(pg, FULL)
        # record
        pg.fill(".record input >> nth=0", "42")
        pg.press(".record input >> nth=0", "Tab")
        self.assertTrue(pg.evaluate("window.svrApp.dirty"))
        self.assertIn("unsaved", pg.inner_text(".pill"))
        # cards: obtain every Extras card, NEW on Match 02
        self.nav(pg, "Cards (Main)")
        pg.click(".tab:has-text('Extras') >> visible=true")
        pg.click(".cardbar .btn:has-text('Obtain all') >> visible=true")
        pg.click(".tab:has-text('Match') >> visible=true")
        pg.click(".crow:has-text('Submission Escape') >> visible=true >> input[type=checkbox] >> nth=1")
        # Created Superstar 1: name, brand, a move, an upper body item
        self.nav(pg, "Created Superstars")
        pg.click(".tab:has-text('Original 1') >> visible=true")
        pg.click(".tab:has-text('Profile') >> visible=true")
        pg.fill("input[aria-label=Name] >> visible=true", "WEBTEST")
        pg.select_option("select[aria-label=Brand] >> visible=true", label="SmackDown")
        pg.click(".tab:has-text('Moves') >> visible=true")
        sel = "select[aria-label='Taunt'] >> visible=true"
        opts = pg.eval_on_selector(sel, "s => [...s.options].map(o => o.text)")
        pg.select_option(sel, label=opts[1])
        pg.click(".tab:has-text('Upper Body') >> visible=true")
        pg.select_option("select[aria-label='Base'] >> visible=true >> nth=1", index=2)
        # Story save 1 money
        self.nav(pg, "Story Mode")
        pg.click(".tab:has-text('Story save 1') >> visible=true")
        pg.click(".tab:has-text('Progress') >> visible=true")
        pg.fill("input[aria-label=Money] >> visible=true", "123456")
        pg.press("input[aria-label=Money] >> visible=true", "Tab")
        data = self.save(pg)
        m = self.decode(data)
        self.assertEqual(m["progress"]["record_table"]["easy"]["wins"], 42)
        self.assertTrue(all(c["obtained"] for c in m["progress"]["cards"]["extras"].values()))
        esc = m["progress"]["cards"]["match"]["02 Submission Escape"]
        self.assertTrue(esc["new"] and esc["obtained"])
        c = m["caw_slots"][0]
        self.assertEqual((c["name"], c["brand"]), ("WEBTEST", "SD"))
        self.assertTrue(str(c["moves"]["taunt"]).startswith(opts[1].split()[0]))
        self.assertEqual(m["story_slots"][0]["progress"]["money"], 123456)
        self.assertFalse(pg.evaluate("window.svrApp.dirty"))
        self.assertIn("saved", pg.inner_text(".pill"))
        # the page now shows what was written
        self.assertEqual(self.model(pg)["caw_slots"][0]["name"], "WEBTEST")
        self.assertEqual(pg.errors, [])

    def test_card_rules(self):
        pg = self.page()
        self.open(pg, FULL)
        self.nav(pg, "Cards (Main)")
        row = ".crow:visible:has-text('Instant Get Up')"
        pg.fill(f"{row} input[type=number]", "5")
        self.assertTrue(pg.is_checked(f"{row} input[type=checkbox] >> nth=0"))          # count > 0 -> obtained
        pg.click(f"{row} input[type=checkbox] >> nth=1")                                 # NEW
        pg.click(f"{row} input[type=checkbox] >> nth=0")                                 # untick obtained
        self.assertFalse(pg.is_checked(f"{row} input[type=checkbox] >> nth=1"))         # clears NEW
        self.assertEqual(pg.input_value(f"{row} input[type=number]"), "0")             # and the count
        e = self.model(pg)["progress"]["cards"]["match"]["03 Instant Get Up"]
        self.assertEqual(e, {"count": 0, "obtained": False, "new": False})

    @unittest.skipUnless(CAS, "no cas_samples")
    def test_superstar_export_import(self):
        pg = self.page()
        self.open(pg, FULL)
        self.nav(pg, "Created Superstars")
        pg.click(".tab:has-text('Original 2') >> visible=true")
        for fmt in ("cas", "json"):
            pg.click(".slotbar .btn:has-text('Export...') >> visible=true")
            pg.select_option(".modal select", fmt)
            with pg.expect_download() as dl:
                pg.click(".modal .btn:has-text('Download')")
            p = os.path.join(self.tmp, dl.value.suggested_filename)
            dl.value.save_as(p)
            self.assertTrue(p.endswith("." + fmt))
            if fmt == "cas":
                self.assertEqual(len(read(p)), 384)
                exported_cas = p
        # import a .cas over Original 3 (asks to replace)
        pg.click(".tab:has-text('Original 3') >> visible=true")
        with pg.expect_file_chooser() as fc:
            pg.click(".slotbar .btn:has-text('Import...') >> visible=true")
        fc.value.set_files(CAS[0])
        pg.click(".modal .btn:has-text('Yes')")
        pg.wait_for_function("window.svrApp.dirty")
        want = json.loads(self.api.dispatch("caw_import", json.dumps(
            {"name": "a.cas", "data_b64": base64.b64encode(read(CAS[0])).decode()})))["ok"]["caw"]["name"]
        self.assertEqual(self.model(pg)["caw_slots"][2]["name"], want)
        self.assertIn(want, pg.inner_text(".tab.sel >> nth=0"))
        # into a Story save, keeping the Story's own attributes
        self.nav(pg, "Story Mode")
        pg.click(".tab:has-text('Story save 2') >> visible=true")
        pg.click(".tab:has-text('Superstar') >> visible=true")
        before = self.model(pg)["story_slots"][1]["progress"]["stats"]
        with pg.expect_file_chooser() as fc:
            pg.click(".slotbar .btn:has-text('Import...') >> visible=true")
        fc.value.set_files(exported_cas)
        pg.click(".modal .btn:has-text('Yes')")          # replace
        pg.click(".modal .btn:has-text('No')")           # keep the Story attributes
        pg.wait_for_timeout(200)
        m = self.model(pg)
        self.assertEqual(m["story_slots"][1]["progress"]["stats"], before)
        data = self.save(pg)
        self.assertEqual(self.decode(data)["caw_slots"][2]["name"], want)
        self.assertEqual(pg.errors, [])

    def test_file_system_access(self):
        """Chrome / Edge on a computer: open and save through file handles (stand-ins here: headless Chrome can't
        show the native dialogs). Save overwrites the opened file after asking; Save As writes the new file."""
        b64 = base64.b64encode(read(FULL)).decode()
        ctx = self.browser.new_context(viewport={"width": 1240, "height": 820})
        self.addCleanup(ctx.close)
        ctx.add_init_script("""
            window.__writes = {};
            const fake = (name, bytes) => ({
              name,
              getFile: async () => new File([bytes], name),
              createWritable: async () => { const parts = []; return {
                write: async (b) => parts.push(new Uint8Array(b)),
                close: async () => { window.__writes[name] = Array.from(parts[0]); } }; },
            });
            window.showOpenFilePicker = async () => [fake("game.dsv", Uint8Array.from(atob("%s"), (c) => c.charCodeAt(0)))];
            window.showSaveFilePicker = async (o) => fake(o.suggestedName.replace(/\\.dsv$/, ".sav"), new Uint8Array());
        """ % b64)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.url)
        pg.wait_for_selector(".loading", state="detached", timeout=20000)
        pg.click(".actions .btn:has-text('Open...')")
        pg.wait_for_selector("text=Save file")
        pg.fill(".record input >> nth=1", "7")
        pg.press(".record input >> nth=1", "Tab")
        pg.click(".actions .btn:has-text('Save'):not(:has-text('As'))")
        self.assertIn("Overwrite", pg.inner_text(".modal"))
        pg.click(".modal .btn:has-text('Overwrite')")
        pg.wait_for_function("window.__writes['game.dsv']")
        data = bytes(pg.evaluate("window.__writes['game.dsv']"))
        self.assertEqual(self.decode(data)["progress"]["record_table"]["easy"]["losses"], 7)
        self.assertEqual(len(data), len(read(FULL)))
        # a second Save doesn't ask again
        pg.fill(".record input >> nth=2", "3")
        pg.press(".record input >> nth=2", "Tab")
        pg.click(".actions .btn:has-text('Save'):not(:has-text('As'))")
        pg.wait_for_function("window.svrApp.dirty === false")
        self.assertEqual(pg.query_selector(".modal"), None)
        # Save As: the picker's file name decides the format (.sav here)
        pg.click(".actions .btn:has-text('Save As...')")
        pg.wait_for_function("Object.keys(window.__writes).some((k) => k.endsWith('.sav'))")
        name = pg.evaluate("Object.keys(window.__writes).find((k) => k.endsWith('.sav'))")
        sav = bytes(pg.evaluate(f"window.__writes['{name}']"))
        self.assertEqual(len(sav), 0x2000)
        self.assertEqual(self.decode(sav)["progress"]["record_table"]["easy"]["draws"], 3)
        self.assertIn(".sav", pg.inner_text(".pill"))
        self.assertEqual(errors, [])

    def test_unsaved_changes_prompt(self):
        pg = self.page()
        self.open(pg, FULL)
        pg.fill(".record input >> nth=0", "9")
        pg.press(".record input >> nth=0", "Tab")
        pg.click(".actions .btn:has-text('Open...')")
        self.assertIn("Save the changes", pg.inner_text(".modal"))
        pg.click(".modal .btn:has-text('Cancel')")
        self.assertTrue(pg.evaluate("window.svrApp.dirty"))
        # Revert throws the change away
        pg.click(".actions .btn.icon")
        pg.click(".popmenu button:has-text('Revert')")
        pg.click(".modal .btn:has-text('Yes')")
        pg.wait_for_selector(".status:has-text('Reverted to')")
        self.assertFalse(pg.evaluate("window.svrApp.dirty"))
        self.assertEqual(self.model(pg)["progress"]["record_table"]["easy"]["wins"],
                         self.decode(read(FULL))["progress"]["record_table"]["easy"]["wins"])

    def test_bad_files(self):
        pg = self.page()
        bad = os.path.join(self.tmp, "notasave.sav")
        with open(bad, "wb") as f:
            f.write(b"hello" * 100)
        with pg.expect_file_chooser() as fc:
            pg.click(".actions .btn:has-text('Open...')")
        fc.value.set_files(bad)
        pg.wait_for_selector(".modal h3.err")
        self.assertIn("doesn't look like", pg.inner_text(".modal"))
        pg.click(".modal .btn:has-text('OK')")
        self.assertIsNone(pg.evaluate("window.svrApp.doc"))

    def test_phone_layout(self):
        pg = self.page(phone=True)
        self.open(pg, FILES[-1])
        self.nav(pg, "Created Superstars")
        self.open_every_tab(pg)
        width = pg.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(width, 390, "nothing should make the phone page scroll sideways")
        self.nav(pg, "Story Mode")
        self.open_every_tab(pg)
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 390)
        data = self.save_as(pg, "sav", "phone")
        self.assertEqual(data, read(FILES[-1])[:0x2000])
        self.assertEqual(pg.errors, [])


if __name__ == "__main__":
    unittest.main()
