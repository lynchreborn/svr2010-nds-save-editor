"""Dark theme. Colours taken from the game logo: SmackDown blue, RAW red, chrome silver on a deep navy."""
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

BG = "#0A0F1C"            # window background (deep navy)
SIDEBAR = "#0D1424"
PANEL = "#111A2E"         # cards / sections
PANEL_2 = "#16213A"       # inputs
BORDER = "#24324F"
TEXT = "#E8ECF4"          # chrome white
MUTED = "#8C97AD"         # silver-grey
BLUE = "#2F7CF6"          # SmackDown blue
BLUE_DARK = "#1E4FA8"
RED = "#D9252F"           # RAW red
RED_DARK = "#A81C24"
GREEN = "#3DD68C"
AMBER = "#F2B33D"

FONT_FAMILY = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"


def fonts(root):
    fams = set(tkfont.families(root))
    fam = next((f for f in (FONT_FAMILY, "Segoe UI", "Helvetica", "Arial") if f in fams), "TkDefaultFont")
    return {
        "body": (fam, 10), "bold": (fam, 10, "bold"), "small": (fam, 9), "title": (fam, 20, "bold"),
        "h2": (fam, 13, "bold"), "brand": (fam, 17, "bold"), "nav": (fam, 12, "bold"),
    }


def apply(root):
    f = fonts(root)
    root.configure(bg=BG)
    root.option_add("*Font", f["body"])
    # dropdown lists of comboboxes are plain Tk listboxes
    root.option_add("*TCombobox*Listbox.background", PANEL_2)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", BLUE)
    root.option_add("*TCombobox*Listbox.selectForeground", TEXT)
    root.option_add("*TCombobox*Listbox.font", f["body"])

    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=BG, foreground=TEXT, fieldbackground=PANEL_2, bordercolor=BORDER,
                 lightcolor=PANEL_2, darkcolor=PANEL_2, troughcolor=PANEL, focuscolor=BLUE,
                 selectbackground=BLUE, selectforeground=TEXT, insertcolor=TEXT, font=f["body"])
    st.map(".", foreground=[("disabled", MUTED)])

    for name, bg in (("TFrame", BG), ("Panel.TFrame", PANEL), ("Side.TFrame", SIDEBAR)):
        st.configure(name, background=bg)
    st.configure("TLabel", background=BG, foreground=TEXT)
    st.configure("Panel.TLabel", background=PANEL)
    st.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=f["small"])
    st.configure("MutedBg.TLabel", background=BG, foreground=MUTED, font=f["small"])
    st.configure("Title.TLabel", background=BG, font=f["title"])
    st.configure("H2.TLabel", background=PANEL, font=f["h2"])
    st.configure("Value.TLabel", background=PANEL, font=f["bold"])
    st.configure("Warn.TLabel", background=PANEL, foreground=AMBER, font=f["small"])
    st.configure("Good.TLabel", background=PANEL, foreground=GREEN, font=f["small"])
    st.configure("Bad.TLabel", background=PANEL, foreground=RED, font=f["small"])

    st.configure("TButton", background=PANEL_2, foreground=TEXT, bordercolor=BORDER, padding=(12, 6),
                 lightcolor=PANEL_2, darkcolor=PANEL_2, relief="flat")
    st.map("TButton", background=[("disabled", PANEL), ("pressed", BLUE_DARK), ("active", BORDER)],
           bordercolor=[("focus", BLUE)])
    st.configure("Accent.TButton", background=RED, lightcolor=RED, darkcolor=RED, bordercolor=RED,
                 font=f["bold"])
    st.map("Accent.TButton", background=[("disabled", PANEL), ("pressed", RED_DARK), ("active", "#E8434C")])
    st.configure("Blue.TButton", background=BLUE, lightcolor=BLUE, darkcolor=BLUE, bordercolor=BLUE)
    st.map("Blue.TButton", background=[("disabled", PANEL), ("pressed", BLUE_DARK), ("active", "#4A8FF8")])
    st.configure("Small.TButton", padding=(8, 3), font=f["small"])

    st.configure("TCheckbutton", background=PANEL, foreground=TEXT, indicatorbackground=PANEL_2,
                 indicatorforeground=TEXT, indicatormargin=(0, 0, 6, 0))
    st.map("TCheckbutton", background=[("active", PANEL)],
           indicatorbackground=[("selected", RED), ("pressed", RED_DARK)])
    st.configure("Bg.TCheckbutton", background=BG)
    st.map("Bg.TCheckbutton", background=[("active", BG)])

    for w in ("TEntry", "TSpinbox", "TCombobox"):
        st.configure(w, fieldbackground=PANEL_2, foreground=TEXT, bordercolor=BORDER, arrowcolor=TEXT,
                     background=PANEL_2, lightcolor=PANEL_2, darkcolor=PANEL_2, padding=4)
        st.map(w, bordercolor=[("focus", BLUE)], lightcolor=[("focus", BLUE)],
               fieldbackground=[("readonly", PANEL_2), ("disabled", PANEL)],
               foreground=[("disabled", MUTED)], arrowcolor=[("disabled", MUTED)])
    st.map("TCombobox", selectbackground=[("readonly", PANEL_2)], selectforeground=[("readonly", TEXT)])

    st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
    st.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(16, 7), bordercolor=BORDER,
                 lightcolor=PANEL, font=f["bold"])
    st.map("TNotebook.Tab", background=[("selected", PANEL_2)], foreground=[("selected", TEXT)],
           lightcolor=[("selected", BLUE)])
    st.configure("Inner.TNotebook", background=PANEL)

    st.configure("Vertical.TScrollbar", background=PANEL_2, troughcolor=BG, bordercolor=BG, arrowcolor=MUTED,
                 lightcolor=PANEL_2, darkcolor=PANEL_2)
    st.map("Vertical.TScrollbar", background=[("active", BORDER)])
    st.configure("TSeparator", background=BORDER)
    st.configure("Treeview", background=PANEL_2, fieldbackground=PANEL_2, foreground=TEXT, bordercolor=BORDER,
                 rowheight=24)
    st.configure("Treeview.Heading", background=PANEL, foreground=MUTED, font=f["bold"], bordercolor=BORDER)
    st.map("Treeview", background=[("selected", BLUE)])
    return f
