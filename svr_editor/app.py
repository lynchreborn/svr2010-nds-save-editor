"""Main window: sidebar navigation, header with Open / Save, page host, status bar."""
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
import webbrowser
from tkinter import filedialog, messagebox, ttk

from . import backend as B
from . import theme as T
from . import updater
from .settings import Settings, log_path, setup_logging
from .version import APP_NAME, APP_VERSION, CREDITS, RELEASES_URL
from .widgets import Changes, Section, route_wheel

log = logging.getLogger("svr_editor")

PAGES = [
    ("main", "Main", "Player record and an overview of the save"),
    ("cards", "Cards (Main)", "The main card collection: Match, Extras and Profile cards"),
    ("caws", "Created Superstars", "Original 1-3: look, attributes, entrance, music and moves"),
    ("story", "Story Mode", "Story saves 1-3: money, attributes, health, Story cards and the Story superstar"),
    ("about", "About & Settings", "Credits, updates and settings"),
]
SAVE_TYPES = [("SvR 2010 saves", "*.dsv *.sav"), ("DeSmuME save", "*.dsv"), ("Raw save (3DS / flashcart)", "*.sav"),
              ("All files", "*.*")]


class App:
    def __init__(self, root, open_path=None, check_updates=True):
        self.root = root
        self.settings = Settings()
        self.fonts = T.apply(root)
        self.changes = Changes(self._mark_dirty)
        self.doc = None
        self.dirty = False
        self.pages = {}
        self.current = None
        self.backed_up = set()
        self.last_notes = []
        self.welcome = None
        self.names, self.names_source = None, None

        root.title(APP_NAME)
        root.minsize(1020, 680)
        try:
            root.geometry(self.settings.get("geometry") or "1240x820")
        except tk.TclError:
            root.geometry("1240x820")
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self._set_icon()
        root.report_callback_exception = self._crash

        self._build_layout()
        self._build_menu()
        for seq, fn in (("<Control-o>", self.open_file), ("<Control-s>", self.save),
                        ("<Control-S>", lambda: self.save(as_=True)), ("<Control-Shift-s>", lambda: self.save(as_=True))):
            root.bind_all(seq, lambda e, fn=fn: (fn(), "break")[1])
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            root.bind_all(seq, route_wheel)

        try:
            B.load_library()
        except B.SvrError as e:
            messagebox.showerror("svr_save.py missing", str(e), parent=root)
            root.after(10, root.destroy)
            return
        self.names, self.names_source = B.load_names(self.settings.get("names_folder") or None)
        self.opts = B.Options(self.names)
        self.show_page("main")
        if open_path:
            root.after(150, lambda: self.open_file(open_path))
        if check_updates and self.settings.get("check_updates"):
            root.after(2500, lambda: self.check_updates(manual=False))

    # ------------------------------------------------------------------------------------- layout
    def _build_layout(self):
        r = self.root
        r.columnconfigure(1, weight=1)
        r.rowconfigure(0, weight=1)

        try:                                                # follow Windows display scaling
            dpi_scale = max(1.0, r.winfo_fpixels("1i") / 96.0)
        except Exception:
            dpi_scale = 1.0
        side = tk.Frame(r, bg=T.SIDEBAR, width=int(240 * dpi_scale))
        side.grid(row=0, column=0, sticky="ns")
        side.pack_propagate(False)
        tk.Label(side, text="SvR 2010 DS", bg=T.SIDEBAR, fg=T.TEXT, font=self.fonts["brand"], anchor="w").pack(
            fill="x", padx=20, pady=(22, 0))
        tk.Label(side, text="Save Editor", bg=T.SIDEBAR, fg=T.MUTED, font=self.fonts["small"], anchor="w").pack(
            fill="x", padx=20)
        stripe = tk.Frame(side, bg=T.SIDEBAR, height=4)     # blue | red, like the logo
        stripe.pack(fill="x", padx=20, pady=(10, 18))
        tk.Frame(stripe, bg=T.BLUE, height=4).place(relx=0, rely=0, relwidth=0.5, relheight=1)
        tk.Frame(stripe, bg=T.RED, height=4).place(relx=0.5, rely=0, relwidth=0.5, relheight=1)

        self.nav = {}
        for key, title, _ in PAGES:
            row = tk.Frame(side, bg=T.SIDEBAR, cursor="hand2")
            row.pack(fill="x", padx=12, pady=1)
            bar = tk.Frame(row, bg=T.SIDEBAR, width=4)
            bar.pack(side="left", fill="y")
            lab = tk.Label(row, text=title, bg=T.SIDEBAR, fg=T.TEXT, font=self.fonts["nav"], anchor="w", padx=12, pady=9)
            lab.pack(side="left", fill="x", expand=True)
            for w in (row, lab):
                w.bind("<Button-1>", lambda e, k=key: self.show_page(k))
            self.nav[key] = (row, bar, lab)

        box = tk.Frame(side, bg=T.PANEL, highlightbackground=T.BORDER, highlightthickness=1)
        box.pack(side="bottom", fill="x", padx=12, pady=14)
        tk.Label(box, text="Developed by", bg=T.PANEL, fg=T.MUTED, font=self.fonts["small"], anchor="w").pack(
            fill="x", padx=12, pady=(10, 0))
        tk.Label(box, text=" × ".join(CREDITS), bg=T.PANEL, fg=T.TEXT, font=self.fonts["bold"], anchor="w").pack(
            fill="x", padx=12)
        tk.Frame(box, bg=T.BORDER, height=1).pack(fill="x", padx=12, pady=8)
        self.side_ver = tk.Label(box, text=f"Version {APP_VERSION}", bg=T.PANEL, fg=T.MUTED, font=self.fonts["small"],
                                 anchor="w", justify="left")
        self.side_ver.pack(fill="x", padx=12, pady=(0, 10))

        main = ttk.Frame(r, padding=(28, 18, 28, 10))
        main.grid(row=0, column=1, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(2, weight=1)
        head = ttk.Frame(main)
        head.grid(row=0, column=0, sticky="ew")
        head.columnconfigure(0, weight=1)
        self.title_lbl = ttk.Label(head, text="", style="Title.TLabel")
        self.title_lbl.grid(row=0, column=0, sticky="w")
        self.sub_lbl = ttk.Label(head, text="", style="MutedBg.TLabel")
        self.sub_lbl.grid(row=1, column=0, sticky="w")
        btns = ttk.Frame(head)
        btns.grid(row=0, column=1, rowspan=2, sticky="e")
        self.pill = tk.Label(btns, text="● No file", bg=T.PANEL, fg=T.MUTED, font=self.fonts["small"], padx=12, pady=5)
        self.pill.pack(side="left", padx=(0, 14))
        ttk.Button(btns, text="Open...", command=self.open_file).pack(side="left")
        self.save_as_btn = ttk.Button(btns, text="Save As...", command=lambda: self.save(as_=True), state="disabled")
        self.save_as_btn.pack(side="left", padx=6)
        self.save_btn = ttk.Button(btns, text="Save", style="Accent.TButton", command=self.save, state="disabled")
        self.save_btn.pack(side="left")
        ttk.Separator(main).grid(row=1, column=0, sticky="ew", pady=(14, 12))
        self.host = ttk.Frame(main)
        self.host.grid(row=2, column=0, sticky="nsew")
        self.status_lbl = ttk.Label(main, text="Open a save to start.", style="MutedBg.TLabel", cursor="hand2")
        self.status_lbl.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.status_lbl.bind("<Button-1>", lambda e: self.show_notes(self.last_notes, force=True))

    def _build_menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=False)
        f.add_command(label="Open...", accelerator="Ctrl+O", command=self.open_file)
        f.add_command(label="Save", accelerator="Ctrl+S", command=self.save)
        f.add_command(label="Save As...", accelerator="Ctrl+Shift+S", command=lambda: self.save(as_=True))
        f.add_separator()
        f.add_command(label="Check the save for problems", command=self.validate)
        f.add_command(label="Revert to the file on disk", command=self.revert)
        f.add_separator()
        f.add_command(label="Exit", command=self.quit)
        m.add_cascade(label="File", menu=f)
        h = tk.Menu(m, tearoff=False)
        h.add_command(label="Check for updates", command=lambda: self.check_updates(manual=True))
        h.add_command(label="Releases page", command=lambda: self.open_url(RELEASES_URL))
        h.add_command(label="Open log file folder", command=lambda: self.open_folder(os.path.dirname(log_path())))
        h.add_separator()
        h.add_command(label="About", command=lambda: self.show_page("about"))
        m.add_cascade(label="Help", menu=h)
        self.root.configure(menu=m)

    def _set_icon(self):
        for d in (os.path.join(B.app_dir(), "assets"), os.path.join(getattr(sys, "_MEIPASS", ""), "assets")):
            ico, png = os.path.join(d, "icon.ico"), os.path.join(d, "icon.png")
            try:
                if sys.platform == "win32" and os.path.isfile(ico):
                    self.root.iconbitmap(default=ico)
                    return
                if os.path.isfile(png):
                    self._icon_img = tk.PhotoImage(file=png)
                    self.root.iconphoto(True, self._icon_img)
                    return
            except tk.TclError:
                continue

    # ------------------------------------------------------------------------------------- pages
    def _make_page(self, key):
        from .pages.about import AboutPage
        from .pages.cards import CardsEditor
        from .pages.caw import CawPage
        from .pages.main import MainPage
        from .pages.story import StoryPage
        if key == "about":
            return AboutPage(self.host, self)
        if key == "main":
            return MainPage(self.host, self)
        if key == "cards":
            ed = CardsEditor(self.host, self.doc.model["progress"]["cards"], self.changes)
            return ed
        if key == "caws":
            return CawPage(self.host, self)
        if key == "story":
            return StoryPage(self.host, self)
        raise KeyError(key)

    def show_page(self, key):
        if key != "about" and self.doc is None:
            self._welcome()
            key_shown = "main"
        else:
            key_shown = key
            if key == "main" and "main" in self.pages:
                self.apply_all()
            if key not in self.pages:
                with self.changes.quiet():
                    self.pages[key] = self._make_page(key)
            for k, p in self.pages.items():
                if k != key:
                    p.pack_forget()
            if self.welcome is not None:
                self.welcome.pack_forget()
            self.pages[key].pack(fill="both", expand=True)
            if key == "main":
                self.pages["main"].refresh()
        self.current = key_shown
        title, sub = next((t, s) for k, t, s in PAGES if k == key_shown)
        if self.doc is None and key != "about":
            title, sub = "Welcome", "Open a SmackDown vs. Raw 2010 (DS) save to start editing"
        self.title_lbl.configure(text=title)
        self.sub_lbl.configure(text=sub)
        for k, (row, bar, lab) in self.nav.items():
            sel = k == key_shown and not (self.doc is None and k != "about")
            off = self.doc is None and k != "about"
            bg = T.PANEL_2 if sel else T.SIDEBAR
            for w in (row, lab):
                w.configure(bg=bg)
            bar.configure(bg=T.RED if sel else bg)
            lab.configure(fg="#4A5670" if off else (T.TEXT if sel else "#C5CCDA"))

    def _welcome(self):
        for p in self.pages.values():
            p.pack_forget()
        if self.welcome is None:
            self.welcome = ttk.Frame(self.host)
            sec = Section(self.welcome, "Open a save",
                          "Supports DeSmuME .dsv files and raw 8 KB .sav files (3DS / TWiLight Menu++, flashcarts, MelonDS). "
                          "Your original file is never changed unless you choose Save, and a backup is kept "
                          "the first time it's overwritten.").pack()
            ttk.Button(sec.body, text="Open save file...", style="Accent.TButton", command=self.open_file).pack(anchor="w")
            Section(self.welcome, "Tips",
                    "Every section is in the sidebar. Values are limited to what the game's own menus allow. "
                    "Anything the editor doesn't understand yet is written back exactly as it was. "
                    "Save As can turn a .dsv into a .sav (and back), for moving a save between DeSmuME "
                    "and a 3DS.").pack()
        self.welcome.pack(fill="both", expand=True)

    def apply_all(self):
        """copy every built page's widget values into the model"""
        if self.doc is None:
            return
        with self.changes.quiet():
            for k in ("main", "cards", "caws", "story"):
                if k in self.pages:
                    self.pages[k].apply()

    def _drop_pages(self):
        for k in list(self.pages):
            if k != "about":
                self.pages.pop(k).destroy()

    def slot_replaced(self, kind, n):
        page = self.pages.get("caws" if kind == "original" else "story")
        if page:
            page.refresh_tab(n)

    # ------------------------------------------------------------------------------------- files
    def _mark_dirty(self):
        if self.doc is not None and not self.dirty:
            self.dirty = True
            self._update_title()

    def _update_title(self):
        if self.doc is None:
            self.root.title(APP_NAME)
            self.pill.configure(text="● No file", fg=T.MUTED)
            return
        name = os.path.basename(self.doc.path)
        self.root.title(f"{'*' if self.dirty else ''}{name} - {APP_NAME}")
        kind = ".dsv" if self.doc.kind == "dsv" else ".sav"
        if self.dirty:
            self.pill.configure(text=f"● {kind}  unsaved changes", fg=T.AMBER)
        else:
            self.pill.configure(text=f"● {kind}  saved", fg=T.GREEN)

    def confirm_discard(self, action="continue"):
        if self.doc is None or not self.dirty:
            return True
        ans = messagebox.askyesnocancel("Unsaved changes",
                                        f"Save the changes to {os.path.basename(self.doc.path)} before you {action}?",
                                        parent=self.root)
        if ans is None:
            return False
        if ans:
            return self.save()
        return True

    def open_file(self, path=None):
        if not self.confirm_discard("open another file"):
            return
        if not path:
            path = self.ask_open(title="Open SvR 2010 save", filetypes=SAVE_TYPES)
            if not path:
                return
        try:
            doc = B.SaveDocument.open(path, self.names)
        except B.SvrError as e:
            return self.error("Can't open this file", str(e))
        self._drop_pages()
        self.doc, self.dirty, self.backed_up = doc, False, set()
        self.settings["last_dir"] = os.path.dirname(path)
        self.settings.save()
        self.save_btn.state(["!disabled"])
        self.save_as_btn.state(["!disabled"])
        self._update_title()
        self.show_page("main")
        log.info("opened %s (%s, crc ok %s)", path, doc.kind, doc.crc_ok)
        self.status(f"Opened {os.path.basename(path)}")
        if not doc.crc_ok:
            bad = ", ".join(n for n, ok in doc.checks if not ok)
            messagebox.showwarning("Checksum mismatch",
                                   f"Some checksums in this save don't match ({bad}).\n\nThe game may treat it as "
                                   f"damaged. The editor recomputes every checksum when you save, which usually "
                                   f"fixes it, but check the values look right first.", parent=self.root)

    def revert(self):
        if self.doc and (not self.dirty or self.confirm("Revert", "Throw away every change since the last save?")):
            self.dirty = False
            self.open_file(self.doc.path)

    def validate(self):
        if self.doc is None:
            return
        self.apply_all()
        try:
            _, _, notes = self.doc.build()
        except B.SvrError as e:
            return self.error("Problem found", str(e))
        messagebox.showinfo("Check", "No problems: this save can be written." +
                            ("\n\nNotes:\n- " + "\n- ".join(notes) if notes else ""), parent=self.root)

    def save(self, as_=False):
        """returns True when the file was written"""
        if self.doc is None:
            return False
        self.apply_all()
        try:
            self.doc.build()
        except B.SvrError as e:
            self.error("Can't save yet", f"{e}\n\nFix that value and save again. Nothing was written.")
            return False
        path, fmt = self.doc.path, self.doc.kind
        if as_:
            base = os.path.splitext(os.path.basename(self.doc.path))[0]
            types = [("DeSmuME save (.dsv)", "*.dsv"), ("Raw save (.sav)", "*.sav")]
            if fmt == "sav":
                types.reverse()
            path = self.ask_save(title="Save as", initialfile=base + "_edited", filetypes=types,
                                 defaultextension="." + fmt)
            if not path:
                return False
            ext = os.path.splitext(path)[1].lower()
            fmt = "dsv" if ext == ".dsv" else "sav"
        try:
            self._backup(path)
            notes = self.doc.write(path, fmt)
        except B.SvrError as e:
            self.error("Save failed", str(e))
            return False
        except OSError as e:
            self.error("Save failed", f"Couldn't make the backup copy:\n{e}")
            return False
        log.info("saved %s as %s", path, fmt)
        self.dirty = False
        keep = self.current
        self._drop_pages()               # the model was refreshed from the written file
        self.show_page(keep or "main")
        self._update_title()
        self.status(f"Saved {os.path.basename(path)} ({'DeSmuME .dsv' if fmt == 'dsv' else 'raw .sav'}), "
                    f"checksums updated", notes)
        return True

    def _backup(self, path):
        if not self.settings.get("backup_on_overwrite") or not os.path.exists(path) or path in self.backed_up:
            return
        bak = path + ".bak"
        if os.path.exists(bak):
            bak = f"{path}.{time.strftime('%Y%m%d-%H%M%S')}.bak"
        shutil.copy2(path, bak)
        self.backed_up.add(path)
        log.info("backup %s", bak)

    def quit(self):
        if not self.confirm_discard("exit"):
            return
        try:
            self.settings["geometry"] = self.root.geometry()
            self.settings.save()
        except tk.TclError:
            pass
        self.root.destroy()

    # ------------------------------------------------------------------------------------- dialogs
    def _initialdir(self):
        d = self.settings.get("last_dir")
        return d if d and os.path.isdir(d) else os.path.expanduser("~")

    def ask_open(self, **kw):
        return filedialog.askopenfilename(parent=self.root, initialdir=self._initialdir(), **kw) or None

    def ask_save(self, **kw):
        return filedialog.asksaveasfilename(parent=self.root, initialdir=self._initialdir(), **kw) or None

    def ask_dir(self, **kw):
        return filedialog.askdirectory(parent=self.root, initialdir=self._initialdir(), **kw) or None

    def error(self, title, msg):
        log.warning("%s: %s", title, msg)
        messagebox.showerror(title, msg, parent=self.root)

    def confirm(self, title, msg):
        return messagebox.askyesno(title, msg, parent=self.root)

    def status(self, text, notes=None):
        self.last_notes = list(notes or [])
        if self.last_notes:
            text += f"   |   {len(self.last_notes)} note(s), click to read"
        self.status_lbl.configure(text=text)

    def show_notes(self, notes, force=False):
        if notes:
            for n in notes:
                log.info("note: %s", n)
            if force or len(notes) <= 3:
                messagebox.showinfo("Notes", "\n\n".join(f"- {n}" for n in notes), parent=self.root)

    def open_url(self, url):
        try:
            webbrowser.open(url)
        except Exception:                       # no browser: show the address instead
            messagebox.showinfo("Link", url, parent=self.root)

    def open_folder(self, d):
        try:
            if sys.platform == "win32":
                os.startfile(d)                  # noqa: S606 - opening a folder for the user
            else:
                subprocess.Popen(["xdg-open" if sys.platform.startswith("linux") else "open", d])
        except OSError as e:
            self.error("Can't open folder", f"{d}\n\n{e}")

    # ------------------------------------------------------------------------------------- updates
    def check_updates(self, manual=False):
        def work():
            try:
                res = updater.latest_release()
                self.root.after(0, lambda: self._update_result(res, None, manual))
            except updater.UpdateError as e:
                msg = str(e)
                self.root.after(0, lambda: self._update_result(None, msg, manual))
        if manual:
            self._about_text("Checking...")
        threading.Thread(target=work, daemon=True).start()

    def _about_text(self, text):
        page = self.pages.get("about")
        if page:
            page.set_update_text(text)

    def _update_result(self, res, err, manual):
        if err:
            self._about_text(err)
            log.info("update check: %s", err)
            if manual:
                messagebox.showinfo("Updates", err, parent=self.root)
            return
        ver = res["version"]
        if updater.is_newer(ver):
            self._about_text(f"Version {ver} is available.")
            if not manual and self.settings.get("skipped_version") == ver:
                return
            if messagebox.askyesno("Update available",
                                   f"{res['name']} is available (you have {APP_VERSION}).\n\n"
                                   f"{res['notes'][:600]}\n\nOpen the download page?", parent=self.root):
                self.open_url(res["url"] or RELEASES_URL)
            elif not manual:
                self.settings["skipped_version"] = ver
                self.settings.save()
        else:
            self._about_text(f"You have the latest version ({APP_VERSION}).")
            if manual:
                messagebox.showinfo("Updates", f"You have the latest version ({APP_VERSION}).", parent=self.root)

    # ------------------------------------------------------------------------------------- crashes
    def _crash(self, exc, val, tb):
        log.error("unhandled error\n%s", "".join(traceback.format_exception(exc, val, tb)))
        try:
            messagebox.showerror("Something went wrong",
                                 f"{exc.__name__}: {val}\n\nNothing was written to your save. Details are in the "
                                 f"log file:\n{log_path()}\n\nIf it keeps happening, please report it on GitHub "
                                 f"with that log.", parent=self.root)
        except tk.TclError:
            pass


def enable_dpi_awareness():
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)      # Windows 8.1+ (10 / 11)
    except (AttributeError, OSError):
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def run(argv):
    setup_logging()
    log.info("start %s %s, Python %s", APP_NAME, APP_VERSION, sys.version.split()[0])
    enable_dpi_awareness()
    root = tk.Tk()
    path = next((a for a in argv if os.path.isfile(a)), None)     # a save dropped on the .exe
    App(root, open_path=path)
    root.mainloop()
    return 0
