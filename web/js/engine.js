// The save engine: svr_save.py + the desktop editor's backend.py, running in the browser through Pyodide
// (Python compiled to WebAssembly). Every call goes through web_api.dispatch and returns plain JSON.
//
// ?engine=bridge (tests only) sends the same calls to a local test server instead of loading Pyodide.

export const PYODIDE_VERSION = "314.0.8";
const PYODIDE_URL = `https://cdn.jsdelivr.net/npm/pyodide@${PYODIDE_VERSION}/`;

// files the engine needs, relative to the folder that holds lib/ and svr_editor/
const LIB_FILES = ["lib/svr_save.py", "lib/svr_tables.py", "lib/moves.csv",
  "svr_editor/__init__.py", "svr_editor/backend.py"];

export class EngineError extends Error {
  constructor(message, crash) { super(message); this.crash = crash || null; }
}

async function fetchText(url) {
  const r = await fetch(url, { cache: "no-cache" });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.text();
}

// Locally the page is served from the repo (web/index.html, lib/ one level up); on GitHub Pages lib/ sits
// next to index.html. Find out which.
async function findRoot() {
  for (const base of ["./", "../"]) {
    try {
      const r = await fetch(base + "lib/svr_save.py", { method: "HEAD", cache: "no-cache" });
      if (r.ok) return base;
    } catch (_) { /* try the next one */ }
  }
  throw new Error("lib/svr_save.py wasn't found next to the page or one folder up.");
}

class Engine {
  constructor(callRaw, kind, version) { this.callRaw = callRaw; this.kind = kind; this.version = version; }
  async call(name, args = {}) {
    const text = await this.callRaw(name, JSON.stringify(args));
    const out = JSON.parse(text);
    if (out.error) throw new EngineError(out.error, out.crash);
    return out.ok;
  }
}

async function pyodideEngine(step) {
  if (typeof WebAssembly !== "object") throw new Error("This browser doesn't support WebAssembly.");
  step("Downloading the Python runtime (about 13 MB the first time, then cached)");
  const { loadPyodide } = await import(PYODIDE_URL + "pyodide.mjs");
  const py = await loadPyodide({ indexURL: PYODIDE_URL });
  step("Loading svr_save.py");
  const root = await findRoot();
  const texts = await Promise.all([...LIB_FILES.map((f) => fetchText(root + f)), fetchText("py/web_api.py")]);
  py.FS.mkdirTree("/app/lib");
  py.FS.mkdirTree("/app/svr_editor");
  LIB_FILES.forEach((f, i) => py.FS.writeFile("/app/" + f, texts[i]));
  py.FS.writeFile("/app/web_api.py", texts[texts.length - 1]);
  py.runPython("import sys\nif '/app' not in sys.path: sys.path.insert(0, '/app')");
  const api = py.pyimport("web_api");
  const dispatch = api.dispatch;
  return new Engine(async (name, args) => dispatch(name, args), "Pyodide", py.version);
}

async function bridgeEngine(step) {
  step("Connecting to the test bridge");
  const callRaw = async (name, args) => {
    const r = await fetch("/__api", { method: "POST", body: JSON.stringify({ name, args }) });
    if (!r.ok) throw new Error("test bridge: HTTP " + r.status);
    return r.text();
  };
  return new Engine(callRaw, "test bridge (CPython)", "n/a");
}

export async function startEngine(step) {
  const bridge = new URLSearchParams(location.search).get("engine") === "bridge";
  const eng = bridge ? await bridgeEngine(step) : await pyodideEngine(step);
  eng.root = bridge ? null : "/app";
  return eng;
}
