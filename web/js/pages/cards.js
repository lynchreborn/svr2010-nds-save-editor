// Card collection editor, used by Cards (Main) and by each Story save. Twin of pages/cards.py.
import { el, button, IntField, Tabs, checkbox } from "../ui.js";

const CAT_TITLES = { match: "Match", extras: "Extras", profile: "Profile" };
const CAT_HELP = {
  match: "Match cards are used up in matches. Count 0-99 (the game cuts anything higher to 99). A card you hold " +
    "is always obtained; obtained with count 0 means you had it and used it up.",
  extras: "Extras are permanent unlocks: arenas, Create-A-Superstar items and finishers. Obtained = unlocked. " +
    "NEW is the tag the Card Gallery shows until you look at the card.",
  profile: "Profile cards are permanent, one per superstar. Obtained = in your gallery.",
};
const EXTRAS_GROUPS = [["Arenas", 0, 25], ["Create-A-Superstar items", 25, 45], ["Finishers", 45, 110]];

class CardRow {
  constructor(entries, key, hasCount, changed) {
    this.entries = entries; this.key = key; this.hasCount = hasCount; this.changed = changed;
    const e = entries[key];
    this.ob = !!e.obtained || (e.count || 0) > 0;
    this.nw = !!e.new;
    this.cnt = e.count || 0;
  }

  build(parent) {
    const [num, ...rest] = this.key.split(" ");
    const name = rest.join(" ");
    this.obBox = checkbox(this.ob, (v) => this.setState({ obtained: v }, true), `${name} obtained`);
    this.nwBox = checkbox(this.nw, (v) => this.setState({ new: v }, true), `${name} NEW`);
    const row = el("div", { class: "crow" + (this.hasCount ? "" : " nocount") },
      el("span", { class: "num" }, num), el("span", {}, name));
    if (this.hasCount) {
      this.count = new IntField(0, 99, { value: this.cnt, label: `${name} count`,
        onChange: (v) => this.setState({ count: v }, true) });
      this.count.input.style.width = "100%";
      row.append(this.count.input);
    }
    row.append(el("span", { class: "c" }, this.obBox), el("span", { class: "c" }, this.nwBox));
    parent.append(row);
  }

  // the game's rules, applied as you click (same as the desktop editor)
  setState({ obtained = null, new: nw = null, count = null }, user = false) {
    if (count !== null && this.hasCount) {
      this.cnt = count;
      if (count > 0) this.ob = true;
    }
    if (obtained !== null) {
      this.ob = obtained;
      if (!obtained) { this.nw = false; if (this.hasCount) this.cnt = 0; }
    }
    if (nw !== null) this.nw = nw && this.ob;
    if (user && nw === true) this.ob = true, this.nw = true;     // ticking NEW ticks Obtained
    this.write();
    this.show();
    this.changed();
  }

  show() {
    if (!this.obBox) return;
    this.obBox.checked = this.ob;
    this.nwBox.checked = this.nw;
    if (this.count && this.count.get() !== this.cnt) this.count.set(this.cnt);
  }

  write() {
    const e = this.entries[this.key];
    for (const k of Object.keys(e)) delete e[k];
    if (this.hasCount) Object.assign(e, { count: this.cnt, obtained: this.ob || this.cnt > 0, new: this.nw && (this.ob || this.cnt > 0) });
    else Object.assign(e, { obtained: this.ob, new: this.nw && this.ob });
  }
}

/** cards = the model's {match: {...}, extras: {...}, profile: {...}} for one collection */
export function cardsEditor(parent, cards, app, id, story = false) {
  const tabs = new Tabs(parent, id, { inner: story });
  for (const cat of Object.keys(cards)) {
    const n = Object.keys(cards[cat]).length;
    tabs.add(`${CAT_TITLES[cat] || cat} (${n})`, (panel) => buildCat(panel, cards[cat], cat, app, story));
  }
  tabs.finish();
  return tabs;
}

function buildCat(panel, entries, cat, app, story) {
  const hasCount = cat === "match";
  const rows = Object.keys(entries).map((k) => new CardRow(entries, k, hasCount, () => app.changed()));
  const all = (fn) => { rows.forEach(fn); app.changed(); };

  const bar = el("div", { class: "cardbar" },
    button("Obtain all", () => all((r) => r.setState({ obtained: true, count: r.hasCount ? Math.max(1, r.cnt) : null })), "small"),
    button("Remove all", () => all((r) => r.setState({ obtained: false })), "small"),
    button("Clear NEW tags", () => all((r) => r.setState({ new: false })), "small"),
    button("Tag obtained as NEW", () => all((r) => r.setState({ new: true })), "small"));
  if (hasCount) {
    const n = new IntField(0, 99, { value: 99, label: "count for every card" });
    bar.append(el("span", { class: "muted", style: "margin-left:10px" }, "Set every count to"), n.input,
      button("Apply", () => all((r) => r.setState({ count: n.get() })), "small"));
  }
  panel.append(bar, el("p", { class: "note" }, CAT_HELP[cat] || ""));

  const list = el("div", { class: "cards" });
  const head = el("div", { class: "crow head" + (hasCount ? "" : " nocount") }, el("span", {}, "#"), el("span", {}, "Card"));
  if (hasCount) head.append(el("span", { class: "c" }, "Count"));
  head.append(el("span", { class: "c hc" }, el("span", { class: "full" }, "Obtained"), el("span", { class: "short" }, "Got")),
    el("span", { class: "c hc" }, "NEW"));
  list.append(head);
  rows.forEach((r, i) => {
    if (cat === "extras" && !story) {
      for (const [title, lo, hi] of EXTRAS_GROUPS) {
        if (i === lo) {
          const inGroup = (x) => { const k = rows.indexOf(x); return k >= lo && k < hi; };
          list.append(el("div", { class: "cgroup" }, el("span", { class: "value" }, `${title}  (${lo + 1}-${hi})`),
            button("Obtain group", () => all((x) => inGroup(x) && x.setState({ obtained: true })), "small"),
            button("Remove group", () => all((x) => inGroup(x) && x.setState({ obtained: false })), "small")));
        }
      }
    }
    r.build(list);
  });
  panel.append(list);
}

export function buildCards(page, app) {
  cardsEditor(page, app.doc.model.progress.cards, app, "cards-main");
  return {};
}
