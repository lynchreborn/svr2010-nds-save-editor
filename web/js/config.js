// Shared constants and settings (kept apart from app.js so the pages can import them without a cycle).
export const APP_NAME = "SvR 2010 DS Save Editor";
export const APP_VERSION = "0.1.0-web";
export const REPO_URL = "https://github.com/lynchreborn/svr2010-nds-save-editor";
export const RELEASES_URL = REPO_URL + "/releases/latest";
export const CREDITS = ["LyonessDen", "Claude"];

export const FS_ACCESS = typeof window.showOpenFilePicker === "function" && typeof window.showSaveFilePicker === "function";
export const SAVE_TYPES = [{ description: "SvR 2010 saves", accept: { "application/octet-stream": [".dsv", ".sav"] } }];

export const settings = {
  get(k, d = null) { try { const v = localStorage.getItem("svr2010." + k); return v === null ? d : JSON.parse(v); } catch (_) { return d; } },
  set(k, v) { try { localStorage.setItem("svr2010." + k, JSON.stringify(v)); return true; } catch (_) { return false; } },
};

