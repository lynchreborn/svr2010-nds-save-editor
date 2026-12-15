// Story Mode saves 1-3: money, the Story superstar's attributes, main health, the Story card set and the Story
// superstar. Story progress is shown but not editable, by design. Twin of pages/story.py.
import { el, button, section, IntField, Tabs, titleCase } from "../ui.js";
import { cardsEditor } from "./cards.js";
import { CawSlotView, healthFull } from "./caw.js";

const STAT_ORDER = ["durability", "power", "submission", "speed"];

class StorySlotView {
  constructor(panel, app, n) {
    Object.assign(this, { app, n });
    this.progressView = null;
    const slot = this.slot();
    if (!slot.in_use) {
      section(panel, "Not started", "This Story Mode slot is empty. Start a Story in the game to use it.");
      return;
    }
    const tabs = new Tabs(panel, "story-slot", { inner: true });
    tabs.add("Progress", (p) => this.progress(p));
    tabs.add("Cards", (p) => cardsEditor(p, this.slot().progress.cards, app, "story-cards", true));
    tabs.add("Superstar", (p) => { this.cawView = new CawSlotView(p, app, "story", n); });
    tabs.finish();
    this.tabs = tabs;
  }

  slot() { return this.app.doc.model.story_slots[this.n]; }

  async progress(f) {
    const app = this.app;
    const p = this.slot().progress;
    let info;
    try {
      info = await app.call("story_info", { slot: this.slot() });
    } catch (e) {
      return app.crash(e, "Reading the Story progress");
    }
    this.info = info;

    const s = section(f, "Editable", "Money, the Story superstar's attributes (training raises these, not the " +
      "Created Superstar's) and main health.");
    const money = new IntField(0, 0xFFFFFFFF, { value: p.money, cls: "w-money", label: "Money",
      onChange: (v) => { this.slot().progress.money = v; app.changed(); } });
    const stats = {};
    const statRow = el("div", { class: "statrow" });
    for (const key of STAT_ORDER) {
      stats[key] = new IntField(0, 10, { value: (p.stats || {})[key] || 0, label: titleCase(key), onChange: (v) => {
        const pr = this.slot().progress;
        pr.stats = { ...pr.stats, [key]: v };
        if (key === "durability") this.durChanged();
        app.changed();
      } });
      statRow.append(el("label", {}, el("span", { class: "muted" }, titleCase(key)), stats[key].input));
    }
    const health = new IntField(0, healthFull(stats.durability.get()), { value: p.health, label: "Main health",
      onChange: (v) => { this.slot().progress.health = v; app.changed(); this.showCondition(); } });
    this.fullLbl = el("span", { class: "muted" });
    this.condLbl = el("div", { class: "good" });
    const hrow = el("div", { class: "row" }, health.input, this.fullLbl,
      button("Heal to full", () => health.set(healthFull(stats.durability.get()), true), "small"));
    s.body.append(el("div", { class: "form" },
      el("span", { class: "lab" }, "Money ($)"), money.input,
      el("span", { class: "lab" }, "Attributes (0-10)"), statRow,
      el("span", { class: "lab" }, "Main health"), hrow,
      el("span"), this.condLbl));
    Object.assign(this, { stats, health });
    this.durChanged();

    const r = section(f, "Story progress (read-only)", "Shown for reference. Changing these by hand only moves the " +
      "calendar without the story events, so the editor keeps them exactly as the game wrote them.");
    const q = (v) => (v === undefined || v === null ? "?" : v);
    const rows = [
      ["Chapter", `${q(info.chapter)}   (week ${q(info.week)}, ${q(info.show)})`],
      ["Day", q(info.day)],
      ["Time played", q(info.time_played)],
      ["Other health values", (info.other_health || []).join(", ") || "?"],
    ];
    if (info.training_points) {
      rows.push(["Training points", Object.entries(info.training_points).map(([k, v]) => `${titleCase(k)} ${v}`).join(", ")]);
    }
    const fmt = (xs) => xs.map((x) => (x === null ? "---" : x)).join(" / ");
    for (const [g, [num, score]] of Object.entries(info.gym_rankings || {})) {
      if ([...num, ...score].some((x) => x !== null)) rows.push([titleCase(g), `number ${fmt(num)}    score ${fmt(score)}`]);
    }
    const kvEl = el("div", { class: "kv" });
    for (const [k, v] of rows) kvEl.append(el("div", {}, k), el("div", {}, String(v)));
    r.body.append(kvEl);
    this.progressView = true;
  }

  durChanged() {
    const full = healthFull(this.stats.durability.get());
    this.health.setRange(0, full);            // lowering Durability pulls health down with it
    this.fullLbl.textContent = `of ${full}  (full = 100 + 10 x Durability)`;
    this.showCondition();
  }

  async showCondition() {
    const mine = (this.condToken = (this.condToken || 0) + 1);
    try {
      const c = await this.app.call("condition", { health: this.health.get(), other_health: this.info.other_health || null,
        durability: this.stats.durability.get() });
      if (mine === this.condToken) this.condLbl.textContent = `Condition icon: ${c.text}`;
    } catch (e) {
      this.condLbl.textContent = "";
    }
  }

  /** after a Story superstar import changed stats / health */
  refreshProgress() {
    if (!this.progressView) return;
    const p = this.slot().progress;
    for (const [k, w] of Object.entries(this.stats)) w.set(p.stats[k]);
    this.durChanged();
    this.health.set(p.health);
    this.showCondition();
  }
}

export function buildStory(page, app) {
  const tabs = new Tabs(page, "story");
  const views = {};
  const label = (n) => { const s = app.doc.model.story_slots[n]; return `Story save ${n + 1}` + (s.in_use ? `: ${s.caw.name}` : " (empty)"); };
  app.doc.model.story_slots.forEach((_, n) => tabs.add(label(n), (panel) => { views[n] = new StorySlotView(panel, app, n); }));
  tabs.finish();
  return {
    refreshTab(n) {
      tabs.setTitle(n, label(n));
      if (views[n]) views[n].refreshProgress();
    },
  };
}
