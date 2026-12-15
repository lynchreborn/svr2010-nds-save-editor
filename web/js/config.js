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


/** a phone or tablet (touch screen, no mouse): saves go to Downloads and have to be copied over the original */
export const IS_PHONE = window.matchMedia("(hover: none) and (pointer: coarse)").matches;

export const PHONE_SAVE_NOTE = "On a phone or tablet, edited saves go to your Downloads folder; the original isn't " +
  "changed. To use the edited save, copy it over the original yourself (with your file manager, or your " +
  "emulator's import option), and keep a copy of the original in case you want to go back.";
