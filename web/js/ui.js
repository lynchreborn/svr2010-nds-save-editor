// Small DOM toolkit: the web twins of the desktop widgets (Section, IntField, Choice, TextField, LazyNotebook)
// plus dialogs and file helpers.

export function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(e.dataset, v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}

export const text = (s, cls) => el("span", { class: cls }, s);

export function button(label, onclick, cls = "", attrs = {}) {
  return el("button", { class: "btn " + cls, type: "button", onclick, ...attrs }, label);
}

/** a panel with a title and muted subtitle; children go in .body */
export function section(parent, title, subtitle) {
  const outer = el("div", { class: "section" },
    title ? el("h2", {}, title) : null,
    subtitle ? el("div", { class: "sub" }, subtitle) : null);
  const body = el("div", { class: "body" });
  outer.append(body);
  parent.append(outer);
  return { outer, body };
}

export function kv(parent, rows) {
  const g = el("div", { class: "kv" });
  for (const [k, v] of rows) g.append(el("div", {}, k), el("div", {}, v));
  parent.append(g);
  return g;
}

/** whole number kept inside lo..hi (clamped when you leave the field, like the desktop spinbox) */
export class IntField {
  constructor(lo, hi, { value = lo, onChange = null, cls = "", label = null } = {}) {
    this.lo = lo; this.hi = hi; this.onChange = onChange;
    this.input = el("input", { type: "number", inputmode: "numeric", min: lo, max: hi, step: 1, class: cls,
      "aria-label": label });
    this.input.addEventListener("input", () => this._typed());
    this.input.addEventListener("change", () => { this.set(this.get()); this._fire(); });
    this.input.addEventListener("wheel", (e) => { if (document.activeElement === this.input) e.preventDefault(); },
      { passive: false });   // scrolling past a field mustn't change it
    this.set(value);
    this.last = this.get();
  }
  _typed() {
    const v = this.input.value;
    if (v === "") return;
    if (!/^\d+$/.test(v)) { this.input.value = String(this.get()); return; }
    if (v.length > String(this.hi).length) this.input.value = v.slice(0, String(this.hi).length);
    this._fire();
  }
  _fire() {
    const v = this.get();
    if (v !== this.last) { this.last = v; if (this.onChange) this.onChange(v); }
  }
  get() {
    const v = parseInt(this.input.value, 10);
    if (Number.isNaN(v)) return this.lo;
    return Math.max(this.lo, Math.min(this.hi, v));
  }
  set(v, fire = false) {
    v = Math.max(this.lo, Math.min(this.hi, parseInt(v, 10) || 0));
    if (this.input.value !== String(v)) this.input.value = String(v);
    if (fire) this._fire(); else this.last = v;
  }
  setRange(lo, hi) { this.lo = lo; this.hi = hi; this.input.min = lo; this.input.max = hi; this.set(this.get(), true); }
  enable(on = true) { this.input.disabled = !on; }
}

/** dropdown over [key, label] items; get()/set() use keys. A key not in the list is added so it isn't lost. */
export class Choice {
  static UNLISTED = "__unlisted__";
  constructor(items = [], { onChange = null, label = null } = {}) {
    this.onChange = onChange;
    this.select = el("select", { "aria-label": label });
    this.keys = [];
    this.select.addEventListener("change", () => { if (this.onChange) this.onChange(this.get()); });
    this.setItems(items, false);
  }
  setItems(items, keep = true) {
    const cur = keep ? this.get() : null;
    this.keys = [];
    const frag = document.createDocumentFragment();
    for (const [k, lab] of items) {
      this.keys.push(k);
      const o = document.createElement("option");
      o.value = String(this.keys.length - 1);
      o.textContent = lab;
      frag.append(o);
    }
    this.select.replaceChildren(frag);
    if (cur !== null && cur !== undefined && this.keys.includes(cur)) this.set(cur);
    else this.select.selectedIndex = -1;          // like the desktop: the old choice isn't in the new list
  }
  get() {
    const i = this.select.selectedIndex;
    return i >= 0 && i < this.keys.length ? this.keys[i] : null;
  }
  set(key, unlistedLabel = null) {
    let i = this.keys.indexOf(key);
    if (i < 0) {
      this.keys.push(key);
      this.select.append(el("option", { value: String(this.keys.length - 1) },
        unlistedLabel || `(not in the menu: ${key})`));
      i = this.keys.length - 1;
    }
    this.select.selectedIndex = i;
  }
  enable(on = true) { this.select.disabled = !on; }
}

/** single-line text limited to maxUnits UTF-16 code units (the game stores UTF-16) */
export class TextField {
  constructor(maxUnits = 10, { value = "", onChange = null, cls = "w-name", label = null } = {}) {
    this.max = maxUnits;
    this.input = el("input", { type: "text", class: cls, autocomplete: "off", spellcheck: "false", "aria-label": label });
    this.input.value = value;
    this.prev = value;
    this.input.addEventListener("input", () => {
      let v = this.input.value.replace(/\0/g, "");
      if (v.length > this.max) v = v.slice(0, this.max);        // JS string length counts UTF-16 units
      if (v !== this.input.value) this.input.value = v;
      if (v !== this.prev) { this.prev = v; if (onChange) onChange(v); }
    });
  }
  get() { return this.input.value; }
}

export function checkbox(checked, onChange, label = null) {
  const c = el("input", { type: "checkbox", "aria-label": label });
  c.checked = !!checked;
  c.addEventListener("change", () => onChange(c.checked));
  return c;
}

const tabMemory = {};             // remembers the open tab of each tab set across page rebuilds

/** tabs whose content is built the first time they are shown */
export class Tabs {
  constructor(parent, id, { inner = false } = {}) {
    this.id = id;
    this.root = el("div", { class: "tabs" });
    this.bar = el("div", { class: "tabbar" + (inner ? " inner" : ""), role: "tablist" });
    this.panels = el("div", { class: "tabpanels" });
    this.root.append(this.bar, this.panels);
    parent.append(this.root);
    this.items = [];
  }
  add(title, builder) {
    const i = this.items.length;
    const tab = el("button", { class: "tab", type: "button", role: "tab", onclick: () => this.show(i) }, title);
    const panel = el("div", { role: "tabpanel", hidden: true });
    this.bar.append(tab);
    this.panels.append(panel);
    this.items.push({ tab, panel, builder, built: false });
    return panel;
  }
  finish() {                      // after all tabs are added: open the remembered tab (or the first)
    if (!this.items.length) return;
    const i = tabMemory[this.id] || 0;
    this.show(i < this.items.length ? i : 0);
  }
  show(i) {
    this.items.forEach((t, k) => {
      t.tab.classList.toggle("sel", k === i);
      t.tab.setAttribute("aria-selected", k === i ? "true" : "false");
      t.panel.hidden = k !== i;
    });
    const t = this.items[i];
    tabMemory[this.id] = i;
    if (!t.built) { t.built = true; t.builder(t.panel); }
    const b = this.bar, tb = t.tab;          // keep the chosen tab visible in a scrolling tab bar
    if (tb.offsetLeft < b.scrollLeft || tb.offsetLeft + tb.offsetWidth > b.scrollLeft + b.clientWidth) {
      b.scrollLeft = Math.max(0, tb.offsetLeft - 24);
    }
  }
  setTitle(i, title) { this.items[i].tab.textContent = title; }
  rebuild(i) {
    const t = this.items[i];
    t.panel.replaceChildren();
    t.built = false;
    if (!t.panel.hidden) { t.built = true; t.builder(t.panel); }
  }
}

// ------------------------------------------------------------------------------------------- dialogs

let modalOpen = 0;
export const isModalOpen = () => modalOpen > 0;

/**
 * buttons: [[key, label, cls]]; resolves with the key of the clicked button (Escape = cancelKey).
 * fields: optional DOM nodes shown under the message.
 */
export function dialog(title, message, buttons = [["ok", "OK", "blue"]], { error = false, fields = null, cancelKey = null } = {}) {
  return new Promise((resolve) => {
    modalOpen++;
    const prevFocus = document.activeElement;
    const box = el("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": title });
    const scrim = el("div", { class: "modal-scrim" }, box);
    const done = (key) => {
      modalOpen--;
      scrim.remove();
      document.removeEventListener("keydown", onKey, true);
      if (prevFocus && prevFocus.focus) prevFocus.focus();
      resolve(key);
    };
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(cancelKey ?? buttons[buttons.length - 1][0]); }
      else if (e.key === "Enter" && !(e.target instanceof HTMLSelectElement)) {
        e.preventDefault(); e.stopPropagation(); done(buttons[0][0]);
      }
    };
    box.append(el("h3", { class: error ? "err" : "" }, title));
    if (message) box.append(el("div", { class: "msg" }, message));
    if (fields) box.append(el("div", { class: "fields" }, fields));
    const row = el("div", { class: "buttons" });
    const btns = buttons.map(([key, label, cls]) => button(label, () => done(key), cls || ""));
    row.append(...btns.slice().reverse());          // primary button last (right), like the desktop dialogs
    box.append(row);
    document.body.append(scrim);
    document.addEventListener("keydown", onKey, true);
    const first = fields ? box.querySelector(".fields input, .fields select") : null;
    (first || btns[0]).focus();
  });
}

export const info = (title, msg) => dialog(title, msg, [["ok", "OK", "blue"]]);
export const error = (title, msg) => dialog(title, msg, [["ok", "OK", "blue"]], { error: true });
export async function confirm(title, msg, yes = "Yes", no = "No") {
  return (await dialog(title, msg, [["yes", yes, "blue"], ["no", no, ""]], { cancelKey: "no" })) === "yes";
}

// ------------------------------------------------------------------------------------------- files

/** ask for a file; resolves with {name, bytes, handle} or null. No 'accept' filter: phones grey out unknown
 *  extensions such as .dsv / .cas, so the content is checked after picking instead. */
export function pickFile() {
  return new Promise((resolve) => {
    const input = el("input", { type: "file", style: "display:none" });
    let settled = false;
    input.addEventListener("change", async () => {
      settled = true;
      const f = input.files && input.files[0];
      input.remove();
      if (!f) return resolve(null);
      resolve({ name: f.name, bytes: new Uint8Array(await f.arrayBuffer()), handle: null });
    });
    input.addEventListener("cancel", () => { if (!settled) { input.remove(); resolve(null); } });
    document.body.append(input);
    input.click();
  });
}

export function download(name, bytes, mime = "application/octet-stream") {
  const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
  const a = el("a", { href: url, download: name, style: "display:none" });
  document.body.append(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 4000);
}

export const b64ToBytes = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
export function bytesToB64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export function titleCase(s) {
  return s.replace(/_/g, " ").replace(/\w\S*/g, (w) => w[0].toUpperCase() + w.slice(1).toLowerCase());
}

export const fmtInt = (n) => Number(n).toLocaleString("en-US");
