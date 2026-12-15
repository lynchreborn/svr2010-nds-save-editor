// Created Superstar (CAW) editor: the 3 Created Superstar slots and the 3 Story superstars. Twin of pages/caw.py, with the
// same rules (Part 1 / Part 2 filter, Metallic hint, card-lock labels) and the same .json / .cas files.
import { el, button, section, IntField, Choice, TextField, Tabs, dialog, error, confirm, pickFile, b64ToBytes,
  bytesToB64, titleCase } from "../ui.js";
import { EngineError } from "../engine.js";
import { FS_ACCESS } from "../config.js";

const RAW = Choice.UNLISTED;
const COLOUR_KEYS = [["tone", "Tone"], ["brightness", "Brightness"], ["brilliance", "Brilliance"]];
const STAT_ORDER = ["durability", "power", "submission", "speed"];
const nice = (s) => titleCase(s).replace("Part1", "Part 1").replace("Part2", "Part 2");
const clone = (o) => JSON.parse(JSON.stringify(o));
const healthFull = (dur) => (100 + 10 * Number(dur)) & 0xFF;

class ColourFields {
  constructor(cells, onChange) {
    this.fields = {};
    for (const [k, lab] of COLOUR_KEYS) {
      const f = new IntField(1, 64, { onChange, label: lab });
      this.fields[k] = f;
      cells.push(el("div", { class: "cf" }, el("span", { class: "muted clab" }, lab), f.input));
    }
  }
  load(colour, def) {
    const c = colour || def;
    for (const [k, f] of Object.entries(this.fields)) f.set(c[k] ?? def[k]);
  }
  get() { return Object.fromEntries(Object.entries(this.fields).map(([k, f]) => [k, f.get()])); }
  enable(on) { for (const f of Object.values(this.fields)) f.enable(on); }
}

/** one attire / head / costume field: dropdown(s) + colour. kind: head, base, top, part, costume, animal */
class PartRow {
  constructor(ed, grid, title, kind, getObj, setObj, { t = null, field = null, ckey = null, colour = true, onSelect = null } = {}) {
    Object.assign(this, { ed, kind, getObj, setObj, t, field, ckey, onSelect });
    const cat = ed.cat;
    this.obj = getObj();
    const pick1 = (k) => this.picked1(k);
    this.c1 = new Choice([], { onChange: pick1, label: title });
    this.c2 = null;
    if (kind === "head") this.c1.setItems(cat.head.find((h) => h.field === field).items);
    else if (kind === "base") this.c1.setItems(cat.base_items[t]);
    else if (kind === "top") this.c1.setItems(cat.garments);
    else if (kind === "part") { this.entries = cat.part_entries[t]; this.c1.setItems(this.entries.map(([k, l]) => [k, l])); }
    else if (kind === "costume") this.c1.setItems(cat.costume_bases[ckey]);
    else if (kind === "animal") this.c1.setItems(cat.animals);
    const cells = [el("span", { class: "lab" }, title), el("div", { class: "c1" }, this.c1.select)];
    const c2cell = el("div", { class: "c2" });
    if (kind === "top" || kind === "costume") {
      this.c2 = new Choice([], { onChange: () => { this.updateColour(); this.commit(); }, label: title + " pattern" });
      c2cell.append(this.c2.select);
    }
    if (!grid.classList.contains("single")) cells.push(c2cell);
    this.colour = colour ? new ColourFields(cells, () => this.commit()) : null;
    if (!colour) cells.push(el("span"), el("span"), el("span"));
    grid.append(...cells);
    this.load(this.obj);
  }

  // --- model -> widgets
  load(obj) {
    this.obj = obj;
    const k = this.kind, cat = this.ed.cat;
    if ("raw_id" in obj) this.c1.set(RAW, `(not in the menu: id ${obj.raw_id}) - kept as is`);
    else if (k === "head" || k === "part" || k === "animal") this.c1.set(obj.menu ?? 0);
    else if (k === "base") this.c1.set(obj.pattern ?? 0);
    else if (k === "top") {
      const g = obj.garment ?? 0;
      this.c1.set(g);
      this.c2.setItems(cat.garment_patterns[g] || [], false);
      if (g) this.c2.set(obj.pattern ?? 1);
    } else if (k === "costume") {
      const b = obj.base ?? 0;
      this.c1.set(b);
      this.c2.setItems((cat.costume_patterns[this.ckey] || {})[b] || [], false);
      if (b) this.c2.set(obj.pattern ?? 1);
    }
    if (this.colour) this.colour.load(obj.colour, cat.default_colour);
    this.updateColour();
  }

  picked1(key) {
    const cat = this.ed.cat;
    let items = null;
    if (this.kind === "top") items = cat.garment_patterns[key || 0] || [];
    else if (this.kind === "costume") items = (cat.costume_patterns[this.ckey] || {})[key || 0] || [];
    if (items) {
      this.c2.setItems(items);
      if (items.length && this.c2.get() === null) this.c2.set(items[0][0]);
    }
    this.updateColour();
    this.commit();
    if (this.onSelect) this.onSelect(this);
  }

  isNone() {
    const k = this.c1.get();
    if (k === RAW) return false;
    if (["part", "animal", "costume"].includes(this.kind)) return k === 0;
    if (this.kind === "head") return this.ed.cat.head.find((h) => h.field === this.field).has_none && k === 0;
    return false;                       // bases keep a colour even on None (bare skin)
  }

  updateColour() {
    if (this.c2) this.c2.enable(![0, RAW, null].includes(this.c1.get()));
    if (this.colour) this.colour.enable(!this.isNone());
  }

  partKind() {
    const k = this.c1.get();
    if (k === RAW) {
      const folder = (parseInt(this.obj.raw_id, 16) >> 1) & 0x3F;
      return this.ed.cat.paint_folders.includes(folder) ? "paint" : "item";
    }
    const e = this.entries.find(([key]) => key === k);
    return e ? e[2] : null;
  }

  /** the game's menu filter: the other slot holds paint -> offer items only, and the other way round */
  filterFor(otherKind) {
    const cur = this.c1.get();
    this.c1.setItems(this.entries.filter(([, , kind]) => otherKind === null || kind === null || kind !== otherKind)
      .map(([k, l]) => [k, l]), false);
    if (cur === RAW) this.c1.set(RAW, `(not in the menu: id ${this.obj.raw_id}) - kept as is`);
    else if (cur !== null) {
      const e = this.entries.find(([k]) => k === cur);
      this.c1.set(cur, e ? e[1] : null);   // an existing two-of-a-kind stays selectable rather than vanishing
    }
  }

  // --- widgets -> model
  value() {
    const k = this.kind, key = this.c1.get();
    const col = this.colour ? this.colour.get() : (this.obj.colour || { ...this.ed.cat.default_colour });
    if (key === RAW || key === null) {
      const o = clone(this.obj);
      if ("colour" in o) o.colour = col;
      return o;
    }
    if (k === "head") return this.isNone() ? { menu: 0 } : { menu: key, colour: col };
    if (k === "base") return { pattern: key, colour: col };
    if (k === "top") return key === 0 ? { garment: key, colour: col } : { garment: key, pattern: this.c2.get() || 1, colour: col };
    if (k === "part" || k === "animal") return key === 0 ? { menu: 0 } : { menu: key, colour: col };
    if (k === "costume") return key === 0 ? { base: 0 } : { base: key, pattern: this.c2.get() || 1, colour: col };
    throw new Error(k);
  }

  commit() {
    const v = this.value();
    this.setObj(v);
    this.obj = v;
    this.ed.app.changed();
  }
}

function gridHeads(cols, single = false) {
  const g = el("div", { class: "prows" + (single ? " single" : "") });
  g.append(el("span", { class: "h" }), el("span", { class: "h" }, cols[0]), el("span", { class: "h" }, cols[1]),
    ...COLOUR_KEYS.map(([, l]) => el("span", { class: "h num" }, l)));
  return g;
}

/** caw = the model dict of one CAW, edited in place. showStats false for Story superstars. */
export class CawEditor {
  constructor(parent, app, caw, showStats, id) {
    Object.assign(this, { app, caw, showStats, cat: app.catalog });
    const tabs = new Tabs(parent, id, { inner: true });
    tabs.add("Profile", (p) => this.profile(p));
    tabs.add("Body & Head", (p) => this.bodyHead(p));
    tabs.add("Upper Body", (p) => this.attire(p, "upper_body", this.cat.upper_areas));
    tabs.add("Lower Body", (p) => this.attire(p, "lower_body", this.cat.lower_areas));
    tabs.add("Costume", (p) => this.costume(p));
    tabs.add("Moves", (p) => this.moves(p));
    tabs.finish();
  }

  ch() { this.app.changed(); }

  profile(f) {
    const c = this.caw;
    let s = section(f, "Identity", "Name, brand, entrance and theme music.");
    const name = new TextField(10, { value: c.name || "", label: "Name", onChange: (v) => { c.name = v; this.ch(); } });
    const brand = new Choice(this.cat.brands, { label: "Brand", onChange: (k) => { if (k !== RAW) { c.brand = k; this.ch(); } } });
    if (this.cat.brands.some(([k]) => k === c.brand)) brand.set(c.brand); else brand.set(RAW, `(unknown brand ${c.brand})`);
    const ent = new Choice(this.cat.wrestlers, { label: "Entrance", onChange: (k) => { c.entrance = { id: k }; this.ch(); } });
    const mus = new Choice(this.cat.wrestlers, { label: "Music", onChange: (k) => { c.music = { id: k }; this.ch(); } });
    ent.set(typeof c.entrance === "object" ? c.entrance.id : c.entrance);
    mus.set(typeof c.music === "object" ? c.music.id : c.music);
    s.body.append(el("div", { class: "form" },
      el("span", { class: "lab" }, "Name"), name.input,
      el("span", { class: "muted hint" }, "10 characters max (all that's known to be safe)"),
      el("span", { class: "lab" }, "Brand"), brand.select,
      el("span", { class: "lab" }, "Entrance"), ent.select,
      el("span", { class: "lab" }, "Music"), mus.select,
      el("span", { class: "muted hint" }, "0-29 = a roster superstar's, 30 = Original (the CAW default)")));
    if (this.showStats) {
      s = section(f, "Attributes", "0-10 bars each. The game doesn't enforce the point budget; values above 10 break " +
        "the bar display, so they're not allowed.");
      const row = el("div", { class: "statrow" });
      for (const key of STAT_ORDER) {
        const w = new IntField(0, 10, { value: c.stats[key], label: titleCase(key),
          onChange: (v) => { c.stats[key] = v; this.ch(); } });
        row.append(el("label", {}, el("span", {}, titleCase(key)), w.input));
      }
      s.body.append(row);
    }
  }

  bodyHead(f) {
    const c = this.caw, b = c.body;
    let s = section(f, "Body", "Changing the body type also switches the bare-skin pieces, like the game does.");
    const bt = new Choice([1, 2, 3, 4, 5].map((i) => [i, `Body type ${i}`]), { label: "Body type",
      onChange: (k) => { b.body_type = k; this.ch(); } });
    bt.set(b.body_type);
    const ht = new IntField(1, 8, { value: b.height, label: "Height", onChange: (v) => { b.height = v; this.ch(); } });
    const skin = el("div", { class: "colours" });
    for (const [k, lab] of COLOUR_KEYS) {
      const w = new IntField(1, 64, { value: b.skin[k], label: "Skin " + lab,
        onChange: (v) => { b.skin = { ...b.skin, [k]: v }; this.ch(); } });
      skin.append(el("label", {}, el("span", { class: "muted" }, lab), w.input));
    }
    s.body.append(el("div", { class: "form" },
      el("span", { class: "lab" }, "Body type"), el("div", { style: "max-width:220px" }, bt.select),
      el("span", { class: "lab" }, "Height (1-8)"), ht.input,
      el("span", { class: "lab" }, "Skin colour"), skin));

    s = section(f, "Head", "Items marked [needs Extras N] only show in the game's menu once that card is obtained. " +
      "Face has no colour menu in the game, so its stored colour is kept.");
    const g = gridHeads(["Item", ""], true);
    for (const h of this.cat.head) {
      new PartRow(this, g, nice(h.field), "head", () => c.head[h.field], (v) => { c.head[h.field] = v; },
        { field: h.field, colour: h.colour });
    }
    s.body.append(g);
  }

  attire(f, secKey, areas) {
    const c = this.caw;
    f.append(el("p", { class: "note" }, "Base = the pattern on the skin (None = bare skin). Part 1 and Part 2 hold one " +
      "body paint or logo and one item (pad, band, boots...), like the game's menus allow. Right / left are the " +
      "superstar's own."));
    for (const { area, slots } of areas) {
      const s = section(f, nice(area));
      const g = gridHeads(["Item / pattern", area === "top" ? "Pattern" : ""], area !== "top");
      const hint = el("div", { class: "warn hintline" });
      const group = {};
      for (const { t, slot, kind } of slots) {
        group[slot] = new PartRow(this, g, nice(slot), kind, () => c[secKey][area][slot],
          (v) => { c[secKey][area][slot] = v; }, { t, onSelect: () => this.areaChanged(group, hint) });
      }
      g.append(hint);
      s.body.append(g);
      this.areaChanged(group, hint);
    }
  }

  areaChanged(group, hint) {
    const p1 = group.part1, p2 = group.part2, base = group.base;
    if (p1 && p2) { p1.filterFor(p2.partKind()); p2.filterFor(p1.partKind()); }
    let metallic;
    if (base.kind === "top") {
      const g = base.c1.get(), p = base.c2.get();
      metallic = Number.isInteger(g) && g >= 1 && (this.cat.top_metallic[g] || []).includes(p);
    } else {
      metallic = (this.cat.metallic[base.t] || []).includes(base.c1.get());
    }
    const msgs = [];
    if (metallic && [p1, p2].some((r) => r && ![0, null].includes(r.c1.get()))) {
      msgs.push("Metallic base: the game keeps these parts but doesn't draw them.");
    }
    if (p1 && p2 && p1.partKind() && p1.partKind() === p2.partKind()) {
      msgs.push("Part 1 and Part 2 are the same kind; the game's menus never allow that (untested in game).");
    }
    hint.textContent = msgs.join("  ");
  }

  costume(f) {
    const c = this.caw;
    const s = section(f, "Costume", "Upper costume and Full Pants are picked in two steps, base then pattern. " +
      "Full Pants hides the trunks in game (they stay in the save).");
    const g = gridHeads(["Base", "Pattern"]);
    new PartRow(this, g, "Upper costume", "costume", () => c.costume.upper, (v) => { c.costume.upper = v; }, { ckey: "upper" });
    new PartRow(this, g, "Full Pants", "costume", () => c.costume.lower, (v) => { c.costume.lower = v; }, { ckey: "lower" });
    new PartRow(this, g, "Animal costume", "animal", () => c.costume.animal, (v) => { c.costume.animal = v; });
    s.body.append(g);
  }

  moves(f) {
    const c = this.caw, mv = c.moves;
    const s = section(f, "Moveset", "Each slot offers the moves of its own category; finishers take any move. " +
      "Names come from moves.csv.");
    const form = el("div", { class: "form", style: "max-width:900px" });
    if (!this.cat.moveset) {
      form.append(el("span", { class: "warn", style: "grid-column:1/-1" },
        "svr_tables.py couldn't be loaded, so moves are shown as raw numbers."));
      for (const [k, v] of Object.entries(mv)) {
        const w = new IntField(0, 0xFFFF, { value: v, label: k, onChange: (x) => { mv[k] = x; this.ch(); } });
        w.input.classList.add("w-money");
        form.append(el("span", { class: "lab" }, k), w.input);
      }
    } else {
      for (const { label, title, cat } of this.cat.moveset) {
        const v = mv[label];
        form.append(el("span", { class: "lab" }, title));
        if (cat === 0) { form.append(el("span", { class: "muted" }, String(v))); continue; }
        const w = new Choice(this.cat.moves[cat], { label: title, onChange: (k) => { mv[label] = k; this.ch(); } });
        const key = typeof v === "number" ? v : String(v).trim().split(" ")[0];
        w.set(key, `${v}  (unnamed)`);
        form.append(w.select);
      }
    }
    s.body.append(form);
  }
}

// ------------------------------------------------------------------------------------------- one slot

/** one CAW slot with Export / Import. kind 'original' (caw_slots[n]) or 'story' (story_slots[n].caw) */
export class CawSlotView {
  constructor(parent, app, kind, n) {
    Object.assign(this, { app, kind, n });
    this.root = el("div");
    parent.append(this.root);
    this.build();
  }

  slot() {
    const m = this.app.doc.model;
    return this.kind === "original" ? m.caw_slots[this.n] : m.story_slots[this.n];
  }

  caw() {
    const s = this.slot();
    if (!s.in_use) return null;
    return this.kind === "original" ? s : s.caw;
  }

  cawWithStats() {
    const c = this.caw();
    if (!c) return null;
    const out = Object.fromEntries(Object.entries(c).filter(([k]) => k !== "slot" && k !== "in_use"));
    if (this.kind === "story") out.stats = { ...this.slot().progress.stats };
    return out;
  }

  title() {
    const c = this.caw();
    const base = this.kind === "original" ? `Slot ${this.n + 1}` : `Story save ${this.n + 1}`;
    return c ? `${base}  -  ${c.name || "(no name)"}` : `${base}  -  empty`;
  }

  build() {
    this.root.replaceChildren();
    const c = this.caw();
    const bar = el("div", { class: "slotbar" }, el("span", { class: "h2" }, this.title()),
      button("Export...", () => this.exportCaw(), "", { disabled: !c }),
      button("Import...", () => this.importCaw()));
    this.root.append(bar);
    if (!c) {
      const s = section(this.root, "Empty slot", this.kind === "original"
        ? "There's no superstar here. Import a .json or .cas file to put one in, or create one in the game."
        : "This Story save hasn't been started.");
      if (this.kind === "original") s.body.append(button("Import a superstar...", () => this.importCaw(), "accent"));
      return;
    }
    new CawEditor(this.root, this.app, c, this.kind === "original", `caw-${this.kind}`);
  }

  async exportCaw() {
    const app = this.app;
    const c = this.cawWithStats();
    const name = (c.name || `caw${this.n + 1}`).trim() || "caw";
    const safe = [...name].filter((ch) => /[\p{L}\p{N} _-]/u.test(ch)).join("").trim() || "caw";
    const types = [{ description: "CAW JSON (editable)", accept: { "application/json": [".json"] } },
      { description: "CAW raw record", accept: { "application/octet-stream": [".cas"] } }];
    let handle = await app.askSaveHandle(`${safe}.json`, types);
    if (handle === null) return;
    let file, fmt;
    if (handle) {
      file = handle.name;
      fmt = file.toLowerCase().endsWith(".cas") ? "cas" : "json";
    } else {
      const nameIn = el("input", { type: "text", value: safe, autocomplete: "off", spellcheck: "false" });
      const fmtSel = el("select", {}, el("option", { value: "json" }, "CAW JSON (editable) .json"),
        el("option", { value: "cas" }, "CAW raw record .cas"));
      const fields = el("div", { style: "display:contents" }, el("label", {}, el("span", { class: "muted" }, "File name"), nameIn),
        el("label", {}, el("span", { class: "muted" }, "Format"), fmtSel));
      const k = await dialog("Export superstar", "The superstar is downloaded as a file you can import into any slot, " +
        "here or in the desktop editor.", [["ok", "Download", "accent"], ["cancel", "Cancel", ""]], { fields, cancelKey: "cancel" });
      if (k !== "ok") return;
      fmt = fmtSel.value;
      file = `${(nameIn.value.trim().replace(/[\\/:*?"<>|]/g, "") || safe).replace(/\.(json|cas)$/i, "")}.${fmt}`;
    }
    let out;
    try {
      out = await app.call("caw_export", { caw: c, fmt });
    } catch (e) {
      if (e instanceof EngineError && !e.crash) return error("Export failed", e.message);
      return app.crash(e, "Exporting the superstar");
    }
    const how = await app.writeOut(handle, file, b64ToBytes(out.data));
    app.status(`Exported ${name} to ${file}${how === "Downloaded" ? " (downloaded)" : ""}`, out.notes);
    app.showNotes(out.notes);
  }

  async importCaw() {
    const app = this.app;
    const picked = await pickFile();
    if (!picked) return;
    if (picked.bytes.length > 1 << 20) return error("Import failed", "That file is far too big to be a superstar file (.json or .cas).");
    let r;
    try {
      r = await app.call("caw_import", { name: picked.name, data_b64: bytesToB64(picked.bytes) });
    } catch (e) {
      if (e instanceof EngineError && !e.crash) return error("Import failed", e.message);
      return app.crash(e, "Importing the superstar");
    }
    await this.put(r.caw, r.notes, picked.name);
  }

  async put(caw, notes = [], source = "") {
    const app = this.app;
    const old = this.caw();
    if (old && !(await confirm("Replace superstar?", `Replace '${old.name}' with '${caw.name}' from ${source}?`))) return false;
    const m = app.doc.model;
    if (this.kind === "original") {
      m.caw_slots[this.n] = { slot: this.n + 1, in_use: true, ...caw };
    } else {
      const s = m.story_slots[this.n];
      const stats = caw.stats;
      delete caw.stats;
      if (await confirm("Story stats", "Use the imported superstar's attributes " +
        `(Durability ${stats.durability}, Power ${stats.power}, Submission ${stats.submission}, Speed ${stats.speed}) ` +
        "for this Story save?\n\nNo keeps the Story save's own trained attributes.")) {
        s.progress.stats = stats;
        s.progress.health = Math.min(s.progress.health, healthFull(stats.durability));
      }
      s.caw = caw;
    }
    app.changed();
    this.build();
    app.slotReplaced(this.kind, this.n);
    app.status(`Imported '${caw.name}'` + (source ? ` from ${source}` : ""), notes);
    app.showNotes(notes);
    return true;
  }
}

export function buildCaws(page, app) {
  const tabs = new Tabs(page, "caws");
  const label = (n) => { const s = app.doc.model.caw_slots[n]; return `Slot ${n + 1}` + (s.in_use ? `: ${s.name}` : " (empty)"); };
  for (let n = 0; n < 3; n++) tabs.add(label(n), (panel) => new CawSlotView(panel, app, "original", n));
  tabs.finish();
  return { refreshTab: (n) => tabs.setTitle(n, label(n)) };
}

export { healthFull, FS_ACCESS };
