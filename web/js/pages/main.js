// Main page: the player record (editable) and an overview of the save (read-only). Twin of pages/main.py.
import { el, section, kv, IntField, fmtInt } from "../ui.js";

const RECORD_ROWS = [["easy", "Easy"], ["normal", "Normal"], ["hard", "Hard"], ["multi_card_play", "Multi-Card Play"]];

export function buildMain(page, app) {
  const rec = app.doc.model.progress.record_table;
  const s = section(page, "Player record", "The Record screen: wins, losses and draws per difficulty (0-99 each).");
  const g = el("div", { class: "record" });
  g.style.cssText = "display:grid;grid-template-columns:minmax(110px,max-content) repeat(3,minmax(64px,90px));gap:6px 16px;align-items:center";
  g.append(el("span"), ...["Wins", "Losses", "Draws"].map((h) => el("span", { class: "muted" }, h)));
  for (const [key, title] of RECORD_ROWS) {
    g.append(el("span", {}, title));
    for (const k of ["wins", "losses", "draws"]) {
      const f = new IntField(0, 99, { value: rec[key][k], label: `${title} ${k}`,
        onChange: (v) => { rec[key][k] = v; app.changed(); } });
      f.input.style.width = "100%";
      g.append(f.input);
    }
  }
  s.body.append(g);

  const overview = el("div");
  page.append(overview);
  let token = 0;

  async function refresh() {
    const mine = ++token;
    let sm;
    try {
      sm = await app.call("summary", { model: app.doc.model });
    } catch (e) {
      return app.crash(e, "Building the overview");
    }
    if (mine !== token) return;                 // a newer refresh started meanwhile
    overview.replaceChildren();
    const doc = app.doc;
    let sec = section(overview, "Save file");
    kv(sec.body, [["File", doc.name],
      ["Format", doc.kind === "dsv" ? "DeSmuME .dsv (save + footer)" : "raw .sav (no footer)"],
      ["Checksums", doc.crc_ok ? "all OK" : "some don't match (the game may reject this save); they're recomputed when you save"]]);

    sec = section(overview, "Created Superstars");
    const used = sm.caws.filter(([, n]) => n !== null).length;
    kv(sec.body, [["Created", `${used} of 3`], ...sm.caws.map(([slot, name]) => [`Original ${slot}`, name !== null ? name : "empty"])]);

    sec = section(overview, "Cards (main collection)");
    const c = sm.cards;
    kv(sec.body, [["Match cards obtained", `${c.match[0]} of ${c.match[1]}`],
      ["Extras unlocked", `${c.extras[0]} of ${c.extras[1]}`], ["Profile cards", `${c.profile[0]} of ${c.profile[1]}`]]);
    sec.body.append(el("div", { class: "value", style: "margin:12px 0 4px" }, "Match cards held"));
    const mg = el("div", { class: "matchgrid" });
    for (const [label, count] of sm.match_counts) {
      mg.append(el("div", {}, el("span", { class: "muted" }, label.split(" ").slice(1).join(" ")),
        el("span", { class: count ? "value" : "muted" }, `x${count}`)));
    }
    sec.body.append(mg);

    sec = section(overview, "Story Mode");
    kv(sec.body, [["Story saves", `${sm.stories.filter((s) => s.in_use).length} of 3`]]);
    for (const st of sm.stories) {
      const box = el("div", { style: "margin-top:10px" });
      if (!st.in_use) box.append(el("div", { class: "muted" }, `Story save ${st.slot}: not started`));
      else {
        box.append(el("div", { class: "value" }, `Story save ${st.slot}: ${st.name}`),
          el("div", { class: "muted" }, `Money $${fmtInt(st.money)}     Health ${st.health} of ${st.health_full}  (${st.condition})`),
          el("div", { class: "muted" }, `Week ${st.week} (Chapter ${st.chapter}, ${st.show})     ${st.day}     Time played ${st.time_played}`));
      }
      sec.body.append(box);
    }
  }
  return { refresh };
}
