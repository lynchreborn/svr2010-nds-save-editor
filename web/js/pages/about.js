// About & Settings: credits, the desktop version, moves.csv choice, technical info. Twin of pages/about.py.
import { el, button, section, kv, pickFile, error } from "../ui.js";
import { APP_NAME, APP_VERSION, CREDITS, REPO_URL, RELEASES_URL, FS_ACCESS, IS_PHONE, PHONE_SAVE_NOTE, settings } from "../config.js";
import { PYODIDE_VERSION } from "../engine.js";

export function buildAbout(page, app) {
  const link = (label, url, cls = "") => el("a", { class: "btn " + cls, href: url, target: "_blank", rel: "noopener" }, label);

  let s = section(page, APP_NAME, `Version ${APP_VERSION} (web)`);
  s.body.append(
    el("div", {}, "A save editor for WWE SmackDown vs. Raw 2010 on the Nintendo DS (US, CXUE)."),
    el("div", { class: "value", style: "margin-top:8px" }, "Developed by " + CREDITS.join(" × ")),
    el("div", { class: "muted", style: "margin:4px 0 8px" }, "Save format research and svr_save.py by LyonessDen with " +
      "Claude. Not affiliated with WWE, THQ or Nintendo."),
    el("div", { class: "row" }, link("GitHub repository", REPO_URL), link("Releases", RELEASES_URL)));

  s = section(page, "Web and desktop versions", "This web version runs the same save code as the Windows desktop " +
    "editor (svr_save.py), in your browser. Your saves never leave this device. It always loads the latest published " +
    "version, so there's nothing to update.");
  s.body.append(el("div", { class: "row" }, link("Get the desktop version (Windows)", RELEASES_URL, "blue")));

  s = section(page, "Saving");
  s.body.append(el("div", {}, FS_ACCESS
    ? "This browser can write files directly: Save writes back into the file you opened (it asks the first time and " +
      "offers to download a backup), and Save As / Export open a normal save dialog."
    : IS_PHONE ? PHONE_SAVE_NOTE
    : "This browser saves by downloading: Save and Save As download the edited save as a new file (usually into " +
      "your Downloads folder) and your original stays as it was. Copy it over the original to use it."));

  s = section(page, "Names (moves.csv)", "Move, entrance and music names come from moves.csv. The bundled one is " +
    "used unless you pick your own (made by svr_tables.py dump). It's kept in this browser and takes effect the next " +
    "time a save is opened.");
  const namesLbl = el("div");
  const showNames = () => {
    const own = settings.get("names_file");
    namesLbl.textContent = `In use: ${app.info.names_source || "none found (moves show as codes like FG362)"}` +
      (own ? `\nChosen file: ${own}` : "");
    namesLbl.style.whiteSpace = "pre-wrap";
  };
  showNames();
  const reinit = async () => {
    try { await app.initEngine(); } catch (e) { return app.crash(e, "Loading moves.csv"); }
    showNames();
    if (app.doc) app.status("moves.csv saved; reopen the save to use it");
  };
  s.body.append(namesLbl, el("div", { class: "row", style: "margin-top:8px" },
    button("Choose moves.csv...", async () => {
      const f = await pickFile();
      if (!f) return;
      const text = new TextDecoder("utf-8").decode(f.bytes);
      if (!/msg_motion_index/.test(text.split("\n")[0] || "")) {
        return error("Not a moves.csv", "That file doesn't have the msg_motion_index / name columns that " +
          "svr_tables.py dump writes.");
      }
      if (!settings.set("names_csv", text) || !settings.set("names_file", f.name)) {
        return error("Couldn't keep it", "This browser didn't let the page store the file (private browsing?).");
      }
      await reinit();
    }),
    button("Use the bundled moves.csv", async () => { settings.set("names_csv", null); settings.set("names_file", null); await reinit(); })));

  const i = app.info;
  s = section(page, "Technical");
  kv(s.body, [
    ["svr_save.py", `format v${i.format_version}` + (i.tested ? "" : "  (newer than this editor was tested with)")],
    ["Move table (svr_tables.py)", i.moves_table ? "loaded" : `missing: ${i.tables_error}`],
    ["Engine", `${app.eng.kind}, Python ${i.python}` + (app.eng.kind === "Pyodide" ? ` (Pyodide ${PYODIDE_VERSION})` : "")],
    ["File access", FS_ACCESS ? "open and save directly" : "upload and download"],
    ["Browser", navigator.userAgent],
  ]);
  return {};
}
