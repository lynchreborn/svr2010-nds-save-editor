// Main window: sidebar, header with Open / Save, page host, status line. The web twin of svr_editor/app.py.
import { startEngine, EngineError } from "./engine.js";
import { el, button, section, dialog, info, error, confirm, pickFile, download, b64ToBytes, bytesToB64,
  isModalOpen } from "./ui.js";
import { APP_NAME, APP_VERSION, REPO_URL, RELEASES_URL, CREDITS, FS_ACCESS, SAVE_TYPES, IS_PHONE, PHONE_SAVE_NOTE,
  settings } from "./config.js";
import { buildMain } from "./pages/main.js";
import { buildCards } from "./pages/cards.js";
import { buildCaws } from "./pages/caw.js";
import { buildStory } from "./pages/story.js";
import { buildAbout } from "./pages/about.js";

const PAGES = [
  ["main", "Main", "Player record and an overview of the save"],
  ["cards", "Cards (Main)", "The main card collection: Match, Extras and Profile cards"],
  ["caws", "Created Superstars", "Original 1-3: look, attributes, entrance, music and moves"],
  ["story", "Story Mode", "Story saves 1-3: money, attributes, health, Story cards and the Story superstar"],
  ["about", "About & Settings", "Credits, the desktop version and settings"],
];
const BUILDERS = { main: buildMain, cards: buildCards, caws: buildCaws, story: buildStory, about: buildAbout };
// ---------------------------------------------------------------------------------------------- app

class App {
  constructor() {
    this.eng = null;
    this.catalog = null;
    this.info = null;
    this.doc = null;            // {name, kind, model, crc_ok, checks}
    this.dirty = false;
    this.handle = null;         // File System Access handle of the open file (Chrome / Edge desktop)
    this.original = null;       // bytes as opened / last saved (Revert, backups)
    this.overwriteAsked = false;
    this.current = "main";
    this.pages = {};
    this.lastNotes = [];
    this.ui = {};
  }

  // ------------------------------------------------------------------------------------------ start-up
  async start() {
    this.buildLayout();
    const step = (t) => { this.ui.loadStep.textContent = t + "..."; };
    try {
      const timeout = new Promise((_, no) => setTimeout(() => no(new Error(
        "Loading took more than 3 minutes. Check your internet connection (the first visit downloads the Python " +
        "runtime from cdn.jsdelivr.net) and try again.")), 180000));
      this.eng = await Promise.race([startEngine(step), timeout]);
      step("Reading the game's menus");
      await Promise.race([this.initEngine(), timeout]);
    } catch (e) {
      console.error(e);
      return this.loadFailed(e);
    }
    this.ui.loading.remove();
    this.showPage("main");
    this.status("Open a save to start.");
  }

  async initEngine() {
    const res = await this.eng.call("init", { root: this.eng.root, names_csv: settings.get("names_csv") });
    this.catalog = res.catalog;
    this.info = res.info;
  }

  loadFailed(e) {
    const box = this.ui.loadBox;
    box.replaceChildren(
      el("div", { class: "h2" }, "The save engine couldn't start"),
      el("p", { class: "muted" }, String(e && e.message || e)),
      el("p", {}, "The web editor runs the save code in your browser, which needs an up-to-date browser with " +
        "WebAssembly and an internet connection the first time. If it keeps failing, use the desktop version for " +
        "Windows: it has every feature, including Created Superstar .json / .cas import and export."),
      el("div", { class: "row" },
        button("Try again", () => location.reload(), "blue"),
        el("a", { class: "btn accent", href: RELEASES_URL, target: "_blank", rel: "noopener" }, "Get the desktop version")));
  }

  buildLayout() {
    const nav = el("nav", { class: "nav", "aria-label": "Sections" });
    this.nav = {};
    for (const [key, title] of PAGES) {
      const b = el("button", { type: "button", onclick: () => { this.closeDrawer(); this.showPage(key); } },
        el("span", { class: "bar" }), el("span", { class: "lab" }, title));
      nav.append(b);
      this.nav[key] = b;
    }
    const sidebar = el("aside", { class: "sidebar", id: "sidebar" },
      el("div", { class: "brand" }, "SvR 2010 DS"), el("div", { class: "brand-sub" }, "Save Editor"),
      el("div", { class: "stripe" }, el("i"), el("i")), nav,
      el("div", { class: "credits" }, el("div", { class: "muted" }, "Developed by"),
        el("div", { class: "value" }, CREDITS.join(" × ")), el("hr"),
        el("div", { class: "muted" }, `Version ${APP_VERSION}`)));

    this.ui.title = el("div", { class: "page-title" });
    this.ui.sub = el("div", { class: "page-sub" });
    this.ui.pill = el("span", { class: "pill" }, "● No file");
    this.ui.openBtn = button("Open...", () => this.openFile());
    this.ui.saveAsBtn = button("Save As...", () => this.save(true), "", { disabled: true });
    this.ui.saveBtn = button("Save", () => this.save(false), "accent", { disabled: true });
    this.ui.moreBtn = button("⋯", (e) => this.moreMenu(e.currentTarget), "icon", { "aria-label": "More", title: "More" });
    const menuBtn = button("☰", () => this.toggleDrawer(), "icon menu-btn", { "aria-label": "Menu" });
    this.ui.topbar = el("header", { class: "topbar" }, menuBtn, el("div", { class: "titles" }, this.ui.title, this.ui.sub),
      el("div", { class: "actions" }, this.ui.pill, this.ui.openBtn, this.ui.saveAsBtn, this.ui.saveBtn, this.ui.moreBtn));
    this.host = el("div", { class: "host", id: "host" });
    this.ui.status = el("div", { class: "status", role: "status", onclick: () => this.showNotes(this.lastNotes, true) });
    const main = el("main", { class: "main" }, this.ui.topbar, el("div", { class: "sep" }), this.host, this.ui.status);
    this.ui.app = el("div", { class: "app" }, sidebar, el("div", { class: "scrim", onclick: () => this.closeDrawer() }), main);

    this.ui.loadStep = el("div", { class: "muted" }, "Starting...");
    this.ui.loadBox = el("div", { class: "box" }, el("div", { class: "brand", style: "padding:0" }, "SvR 2010 DS"),
      el("div", { class: "muted" }, "Save Editor"), el("div", { class: "bar" }, el("i")), this.ui.loadStep);
    this.ui.loading = el("div", { class: "loading" }, this.ui.loadBox);
    document.body.replaceChildren(this.ui.app, this.ui.loading);

    new ResizeObserver(() => document.documentElement.style.setProperty("--topbar-h", this.ui.topbar.offsetHeight + "px"))
      .observe(this.ui.topbar);
    document.addEventListener("keydown", (e) => this.onKey(e));
    window.addEventListener("beforeunload", (e) => { if (this.dirty) { e.preventDefault(); e.returnValue = ""; } });
    for (const ev of ["dragenter", "dragover"]) {
      document.addEventListener(ev, (e) => { if (this.eng && e.dataTransfer?.types?.includes("Files")) {
        e.preventDefault(); this.ui.app.classList.add("drop"); } });
    }
    document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) this.ui.app.classList.remove("drop"); });
    document.addEventListener("drop", async (e) => {
      this.ui.app.classList.remove("drop");
      const f = e.dataTransfer?.files?.[0];
      if (!f || !this.eng) return;
      e.preventDefault();
      this.openFile({ name: f.name, bytes: new Uint8Array(await f.arrayBuffer()), handle: null });
    });
  }

  onKey(e) {
    if (!this.eng || isModalOpen() || !(e.ctrlKey || e.metaKey)) return;
    const k = e.key.toLowerCase();
    if (k === "o") { e.preventDefault(); this.openFile(); }
    else if (k === "s") { e.preventDefault(); this.save(e.shiftKey); }
  }

  toggleDrawer() { this.ui.app.classList.toggle("drawer"); }
  closeDrawer() { this.ui.app.classList.remove("drawer"); }

  moreMenu(anchor) {
    document.querySelector(".popmenu")?.remove();
    const close = () => { menu.remove(); document.removeEventListener("pointerdown", away, true); };
    const away = (e) => { if (!menu.contains(e.target) && e.target !== anchor) close(); };
    const item = (label, fn, enabled = true) => el("button", { type: "button", disabled: !enabled,
      onclick: () => { close(); fn(); } }, label);
    const menu = el("div", { class: "popmenu", role: "menu" },
      item("Check the save for problems", () => this.validate(), !!this.doc),
      item("Revert to the opened file", () => this.revert(), !!this.doc),
      el("hr"),
      item("Desktop version (Windows)", () => window.open(RELEASES_URL, "_blank", "noopener")),
      item("GitHub repository", () => window.open(REPO_URL, "_blank", "noopener")),
      item("About & Settings", () => this.showPage("about")));
    document.body.append(menu);
    const r = anchor.getBoundingClientRect();
    menu.style.top = `${r.bottom + window.scrollY + 4}px`;
    menu.style.left = `${Math.max(8, Math.min(r.right - menu.offsetWidth, window.innerWidth - menu.offsetWidth - 8)) + window.scrollX}px`;
    setTimeout(() => document.addEventListener("pointerdown", away, true));
  }

  // ------------------------------------------------------------------------------------------ pages
  showPage(key) {
    const noDoc = !this.doc && key !== "about";
    const shown = noDoc ? "main" : key;
    for (const p of Object.values(this.pages)) p.el.hidden = true;
    this.ui.welcome?.remove();
    if (noDoc) {
      this.host.append(this.welcome());
    } else {
      if (!this.pages[key]) {
        const pageEl = el("div", { class: "page" });
        this.host.append(pageEl);
        this.pages[key] = { el: pageEl, ...(BUILDERS[key](pageEl, this) || {}) };
      }
      const p = this.pages[key];
      p.el.hidden = false;
      if (p.refresh) p.refresh();
    }
    this.current = shown;
    let [, title, sub] = PAGES.find((p) => p[0] === shown);
    if (noDoc) { title = "Welcome"; sub = "Open a SmackDown vs. Raw 2010 (DS) save to start editing"; }
    this.ui.title.textContent = title;
    this.ui.sub.textContent = sub;
    for (const [k, b] of Object.entries(this.nav)) {
      const sel = k === shown && !(noDoc && k !== "about");
      b.classList.toggle("sel", sel);
      b.classList.toggle("off", !this.doc && k !== "about");
      if (sel) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    }
    this.host.scrollTop = 0;
    if (window.matchMedia("(max-width: 820px)").matches) window.scrollTo(0, 0);
  }

  welcome() {
    const w = el("div", { class: "page" });
    const s = section(w, "Open a save",
      "Supports DeSmuME .dsv files and raw 8 KB .sav files (3DS / TWiLight Menu++, flashcarts, MelonDS). " +
      "Everything happens in your browser: your save never leaves this device. " +
      (FS_ACCESS ? "Save writes back to the file you opened (you're asked first); Save As makes a new file."
        : IS_PHONE ? PHONE_SAVE_NOTE : "Edited saves are downloaded as a new file, so your original is never changed."));
    s.body.append(button("Open save file...", () => this.openFile(), "accent"));
    section(w, "Tips",
      "Every section is in the " + (window.matchMedia("(max-width: 820px)").matches ? "☰ menu" : "sidebar") +
      ". Values are limited to what the game's own menus allow. Anything the editor doesn't understand yet is " +
      "written back exactly as it was. Save As can turn a .dsv into a .sav (and back), for moving a save between " +
      "DeSmuME and a 3DS or melonDS. On a phone, use your browser's \"Add to Home Screen\" to keep the editor " +
      "one tap away.");
    this.ui.welcome = w;
    return w;
  }

  dropPages() {
    for (const [k, p] of Object.entries(this.pages)) {
      if (k === "about") continue;
      p.el.remove();
      delete this.pages[k];
    }
  }

  /** a Created Superstar / Story superstar was replaced: refresh tab titles elsewhere */
  slotReplaced(kind, n) {
    const p = this.pages[kind === "original" ? "caws" : "story"];
    if (p && p.refreshTab) p.refreshTab(n);
  }

  // ------------------------------------------------------------------------------------------ state
  changed() {
    if (this.doc && !this.dirty) { this.dirty = true; this.updateTitle(); }
  }

  updateTitle() {
    const pill = this.ui.pill;
    pill.classList.remove("dirty", "saved");
    this.ui.saveBtn.classList.remove("dirty");
    if (!this.doc) {
      document.title = APP_NAME;
      pill.textContent = "● No file";
      return;
    }
    document.title = `${this.dirty ? "*" : ""}${this.doc.name} - ${APP_NAME}`;
    const kind = this.doc.kind === "dsv" ? ".dsv" : ".sav";
    pill.textContent = `● ${kind}  ${this.dirty ? "unsaved changes" : "saved"}`;
    pill.classList.add(this.dirty ? "dirty" : "saved");
    this.ui.saveBtn.classList.toggle("dirty", this.dirty);
    this.ui.saveBtn.title = this.dirty ? "Unsaved changes" : "";
  }

  status(text, notes = null) {
    this.lastNotes = [...(notes || [])];
    if (this.lastNotes.length) text += `   |   ${this.lastNotes.length} note(s), ${matchMedia("(hover: none)").matches ? "tap" : "click"} to read`;
    this.ui.status.textContent = text;
  }

  showNotes(notes, force = false) {
    if (notes && notes.length && (force || notes.length <= 3)) info("Notes", notes.map((n) => "- " + n).join("\n\n"));
  }

  async call(name, args) {
    document.body.classList.add("busy");
    try { return await this.eng.call(name, args); } finally { document.body.classList.remove("busy"); }
  }

  async crash(e, what) {
    console.error(e);
    const detail = e instanceof EngineError && e.crash ? "\n\n" + e.crash.split("\n").slice(-4).join("\n") : "";
    await error("Something went wrong", `${what}: ${e.message || e}\n\nNothing was written to your save. If it keeps ` +
      `happening, please report it on GitHub with this message.${detail}`);
  }

  // ------------------------------------------------------------------------------------------ files
  async confirmDiscard(action) {
    if (!this.doc || !this.dirty) return true;
    const ans = await dialog("Unsaved changes", `Save the changes to ${this.doc.name} before you ${action}?`,
      [["yes", "Save", "blue"], ["no", "Don't save", ""], ["cancel", "Cancel", ""]], { cancelKey: "cancel" });
    if (ans === "cancel") return false;
    if (ans === "yes") return this.save(false);
    return true;
  }

  async pickSave() {
    if (FS_ACCESS) {
      try {
        const [handle] = await window.showOpenFilePicker({ types: SAVE_TYPES, excludeAcceptAllOption: false });
        const f = await handle.getFile();
        return { name: f.name, bytes: new Uint8Array(await f.arrayBuffer()), handle };
      } catch (e) {
        if (e.name === "AbortError") return null;
        console.warn("file picker failed, using the plain one", e);
      }
    }
    return pickFile();
  }

  async openFile(picked = null, { reverting = false } = {}) {
    if (!this.eng) return;
    if (!reverting && !(await this.confirmDiscard("open another file"))) return;
    picked = picked || (await this.pickSave());
    if (!picked) return;
    if (picked.bytes.length > 1 << 20) {
      return error("Can't open this file", "That file is much bigger than an SvR 2010 save (8 KB, or 8 KB + 122 bytes " +
        "for DeSmuME). Pick the .dsv or .sav file of the game.");
    }
    let st;
    try {
      st = await this.call("open", { name: picked.name, data_b64: bytesToB64(picked.bytes) });
    } catch (e) {
      if (e instanceof EngineError && !e.crash) return error("Can't open this file", e.message);
      return this.crash(e, "Opening the file");
    }
    this.setDoc(st, picked.name);
    this.handle = picked.handle;
    this.original = picked.bytes;
    this.overwriteAsked = false;
    this.ui.saveBtn.disabled = this.ui.saveAsBtn.disabled = false;
    this.dropPages();
    this.updateTitle();
    this.showPage("main");
    this.status(`${reverting ? "Reverted to" : "Opened"} ${picked.name}`);
    if (!st.crc_ok) {
      const bad = st.checks.filter(([, ok]) => !ok).map(([n]) => n).join(", ");
      await dialog("Checksum mismatch", `Some checksums in this save don't match (${bad}).\n\nThe game may treat it ` +
        "as damaged. The editor recomputes every checksum when you save, which usually fixes it, but check the " +
        "values look right first.", [["ok", "OK", "blue"]]);
    }
  }

  setDoc(st, name) {
    this.doc = { name, kind: st.kind, model: st.model, crc_ok: st.crc_ok, checks: st.checks };
    this.dirty = false;
  }

  async revert() {
    if (!this.doc) return;
    if (this.dirty && !(await confirm("Revert", "Throw away every change since the file was opened or last saved?"))) return;
    await this.openFile({ name: this.doc.name, bytes: this.original, handle: this.handle }, { reverting: true });
  }

  async validate() {
    if (!this.doc) return;
    try {
      const r = await this.call("validate", { model: this.doc.model });
      await info("Check", "No problems: this save can be written." +
        (r.notes.length ? "\n\nNotes:\n- " + r.notes.join("\n- ") : ""));
    } catch (e) {
      if (e instanceof EngineError && !e.crash) return error("Problem found", e.message);
      return this.crash(e, "Checking the save");
    }
  }

  /** returns true when the file was written (or downloaded) */
  async save(as = false) {
    if (!this.doc) return false;
    try {
      await this.call("validate", { model: this.doc.model });
    } catch (e) {
      if (e instanceof EngineError && !e.crash) {
        await error("Can't save yet", `${e.message}\n\nFix that value and save again. Nothing was written.`);
        return false;
      }
      await this.crash(e, "Checking the save");
      return false;
    }
    let name = this.doc.name, fmt = this.doc.kind, handle = as ? null : this.handle;
    if (as) {
      const base = name.replace(/\.[^.]*$/, "") + "_edited";
      if (FS_ACCESS) {
        try {
          const types = [{ description: "DeSmuME save (.dsv)", accept: { "application/octet-stream": [".dsv"] } },
            { description: "Raw save (.sav)", accept: { "application/octet-stream": [".sav"] } }];
          if (fmt === "sav") types.reverse();
          handle = await window.showSaveFilePicker({ suggestedName: `${base}.${fmt}`, types });
          name = handle.name;
          const ext = name.toLowerCase().split(".").pop();
          fmt = ext === "dsv" ? "dsv" : ext === "sav" ? "sav" : fmt;
        } catch (e) {
          if (e.name === "AbortError") return false;
          console.warn("save picker failed, downloading instead", e);
          handle = null;
        }
      }
      if (!handle) {
        const r = await this.saveAsDialog(base, fmt);
        if (!r) return false;
        ({ name, fmt } = r);
      }
    } else if (handle && !this.overwriteAsked) {
      const ans = await dialog("Overwrite the file?", `Save writes your changes into ${name}.\n\nThe desktop editor keeps ` +
        "a .bak copy the first time it overwrites a file; a browser can't put one next to it, so you can download a " +
        "backup of the original first.", [["over", "Overwrite", "accent"], ["bak", "Download a backup, then overwrite", ""],
        ["cancel", "Cancel", ""]], { cancelKey: "cancel" });
      if (ans === "cancel") return false;
      if (ans === "bak") download(name + ".bak", this.original);
      this.overwriteAsked = true;
    }
    let out;
    try {
      out = await this.call("save", { model: this.doc.model, fmt, name });
    } catch (e) {
      if (e instanceof EngineError && !e.crash) { await error("Save failed", e.message); return false; }
      await this.crash(e, "Saving");
      return false;
    }
    const bytes = b64ToBytes(out.data);
    let how = "Saved";
    if (handle) {
      try {
        const w = await handle.createWritable();
        await w.write(bytes);
        await w.close();
      } catch (e) {
        console.warn("writing to the file failed, downloading instead", e);
        handle = null;
      }
    }
    if (!handle) { download(name, bytes); how = "Downloaded"; }
    this.handle = handle;
    this.original = bytes;
    this.setDoc(out.state, name);
    const keep = this.current;
    this.dropPages();
    this.showPage(keep);
    this.updateTitle();
    this.status(`${how} ${name} (${fmt === "dsv" ? "DeSmuME .dsv" : "raw .sav"}), checksums updated` +
      (how === "Downloaded" && IS_PHONE ? ". Copy it over your original save to use it" : ""), out.notes);
    if (how === "Downloaded" && IS_PHONE && !this.phoneTipShown) {
      this.phoneTipShown = true;                 // once per visit
      await info("Saved to Downloads", `${name} is in your Downloads folder.\n\n${PHONE_SAVE_NOTE}`);
    }
    return true;
  }

  saveAsDialog(base, fmt) {
    const nameIn = el("input", { type: "text", value: base, autocomplete: "off", spellcheck: "false" });
    const fmtSel = el("select", {},
      el("option", { value: "dsv" }, "DeSmuME save (.dsv)"), el("option", { value: "sav" }, "Raw save (.sav): 3DS, melonDS, flashcarts"));
    fmtSel.value = fmt;
    const fields = el("div", {}, el("label", {}, el("span", { class: "muted" }, "File name"), nameIn),
      el("label", {}, el("span", { class: "muted" }, "Format"), fmtSel));
    fields.style.display = "contents";
    return dialog("Save as", "The edited save is downloaded as a new file.", [["ok", "Download", "accent"], ["cancel", "Cancel", ""]],
      { fields, cancelKey: "cancel" }).then((k) => {
      if (k !== "ok") return null;
      let n = nameIn.value.trim().replace(/[\\/:*?"<>|]/g, "") || "save";
      n = n.replace(/\.(dsv|sav)$/i, "");
      return { name: `${n}.${fmtSel.value}`, fmt: fmtSel.value };
    });
  }

  /** native "save as" dialog where the browser has one: a handle, null (cancelled) or undefined (not available) */
  async askSaveHandle(suggestedName, types) {
    if (!FS_ACCESS) return undefined;
    try {
      return await window.showSaveFilePicker({ suggestedName, types });
    } catch (e) {
      if (e.name === "AbortError") return null;
      console.warn("save picker failed, downloading instead", e);
      return undefined;
    }
  }

  /** write bytes to a handle, or download them; returns "Saved" / "Downloaded" */
  async writeOut(handle, name, bytes) {
    if (handle) {
      try {
        const w = await handle.createWritable();
        await w.write(bytes);
        await w.close();
        return "Saved";
      } catch (e) {
        console.warn("writing failed, downloading instead", e);
      }
    }
    download(name, bytes);
    return "Downloaded";
  }
}

export const app = new App();
window.svrApp = app;              // for the tests and for anyone poking around in the console
app.start();
