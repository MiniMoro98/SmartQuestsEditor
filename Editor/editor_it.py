#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SmartQuests Editor (Python / Tkinter)

Editor grafico per il file quests.yml del plugin SmartQuests.

Requisiti:  Python 3.8+  e  PyYAML     ->   pip install pyyaml
Avvio:      python smartquests_editor.py [percorso/quests.yml]

Novita' rispetto a un editor "a pagina singola":
  * lista missioni con ricerca e missioni disabilitate in grigio
  * tutte le chiavi del plugin: community-quest, timeout, items custom, remove-item
  * anteprima live dei codici colore Minecraft (&a, &l, ...)
  * le chiavi sconosciute di una missione vengono conservate
  * l'intestazione con i commenti del file originale viene mantenuta
  * backup automatico (quests.yml.bak) al primo salvataggio
  * rinomina di una missione con aggiornamento automatico di "unlockmission"
"""

import copy
import os
import re
import shutil
import sys
import textwrap
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import yaml

# --------------------------------------------------------------------------
#  Costanti
# --------------------------------------------------------------------------

MISSION_TYPES = [
    "kill", "break", "place", "enchant", "fishing", "claim", "consume", "world",
    "tame", "breed", "shear", "craft", "crafter", "brew", "click", "interact",
    "money", "exp", "region", "farm", "effect", "trade", "sleep", "mythicmob",
    "playtime", "move", "inventory", "achievement", "biome", "smelt",
]

COMMON_ITEMS = [
    "APPLE", "ARROW", "BOW", "BREAD", "CHEST", "COAL", "COBBLESTONE", "COMPASS",
    "COOKIE", "DIAMOND", "DIAMOND_AXE", "DIAMOND_PICKAXE", "DIAMOND_SWORD",
    "DIRT", "DIRT_PATH", "EMERALD", "ENCHANTED_BOOK", "FISHING_ROD", "GLASS",
    "GOLD_INGOT", "GRASS_BLOCK", "IRON_AXE", "IRON_INGOT", "IRON_PICKAXE",
    "IRON_SWORD", "MAP", "NETHER_STAR", "OAK_DOOR", "OAK_LOG", "PAPER",
    "PLAYER_HEAD", "POTION", "SHIELD", "STONE", "SUGAR_CANE", "TORCH",
    "WHEAT", "WOODEN_SWORD", "BOOK", "CLOCK", "EXPERIENCE_BOTTLE",
]

MC_COLORS = {
    "0": "#000000", "1": "#0000AA", "2": "#00AA00", "3": "#00AAAA",
    "4": "#AA0000", "5": "#AA00AA", "6": "#FFAA00", "7": "#AAAAAA",
    "8": "#555555", "9": "#5555FF", "a": "#55FF55", "b": "#55FFFF",
    "c": "#FF5555", "d": "#FF55FF", "e": "#FFFF55", "f": "#FFFFFF",
}

QUEST_KEY_ORDER = [
    "enable", "unlockmission", "category", "repeatable", "gui-view-default",
    "community-quest", "disable-worlds", "display", "rewards", "timeout",
    "mission",
]
DISPLAY_KEY_ORDER = ["item", "title", "lore"]
REWARDS_KEY_ORDER = ["message", "commands", "money", "exp", "item", "items"]

MAX_CONDITIONS = 10

DEFAULT_HEADER = (
    "# SmartQuests - quests.yml\n"
    "# Generato da SmartQuests Editor (Python)\n\n"
)


def new_quest_template(name="new_quest"):
    return {
        "enable": True,
        "unlockmission": "none",
        "category": "type",
        "repeatable": 0,
        "gui-view-default": True,
        "community-quest": False,
        "disable-worlds": [],
        "display": {
            "item": "PAPER",
            "title": "&aMissione " + name,
            "lore": ["&eProgression:", "&fProgresso: %p1%", "", "&eRewards:"],
        },
        "rewards": {
            "message": ["&6Rewards:"],
            "commands": [],
            "money": 0,
            "exp": 0,
        },
        "mission": {"1": {"type": "break", "object": "STONE", "amount": 1}},
    }


# --------------------------------------------------------------------------
#  Lettura / scrittura del file (nessuna dipendenza da Tkinter)
# --------------------------------------------------------------------------

def read_quests_file(path):
    """Ritorna (header, quests, extra_top_level)."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"^quests:\s*$", text, re.M)
    header = text[: m.start()] if m else ""
    data = yaml.safe_load(text) or {}
    if not isinstance(data, dict):
        raise ValueError("Il file non contiene una mappa YAML valida.")
    quests = data.pop("quests", None) or {}
    if not isinstance(quests, dict):
        raise ValueError("La sezione 'quests' non e' valida.")
    quests = {str(k): (v if isinstance(v, dict) else {}) for k, v in quests.items()}
    return header, quests, data


def dump_quests(quests, header="", extra=None):
    """Serializza le missioni mantenendo lo stile del plugin."""
    parts = []
    if header.strip():
        parts.append(header.rstrip("\n") + "\n\n")
    parts.append("quests:\n")
    for name, q in quests.items():
        block = yaml.safe_dump(
            {name: q}, sort_keys=False, allow_unicode=True,
            default_flow_style=False, width=10 ** 6, indent=2,
        )
        parts.append("\n" + textwrap.indent(block, "  "))
    if extra:
        parts.append("\n" + yaml.safe_dump(extra, sort_keys=False, allow_unicode=True))
    return "".join(parts)


def write_text_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def conditions_of(quest):
    """Lista ordinata delle condizioni di una missione."""
    raw = quest.get("mission") or {}
    items = []
    for k, v in raw.items():
        try:
            idx = int(k)
        except (TypeError, ValueError):
            idx = 10 ** 6
        items.append((idx, v if isinstance(v, dict) else {}))
    items.sort(key=lambda t: t[0])
    return [copy.deepcopy(v) for _, v in items]


def unlock_list(quest):
    u = quest.get("unlockmission")
    if not u or u == "none":
        return []
    if isinstance(u, str):
        return [u]
    return [str(x) for x in u]


def parse_number(text, label):
    text = text.strip()
    if text == "":
        return 0
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text.replace(",", "."))
    except ValueError:
        raise ValueError("%s deve essere un numero." % label)


# --------------------------------------------------------------------------
#  Anteprima colori Minecraft
# --------------------------------------------------------------------------

_CODE_RE = re.compile(r"[&\u00a7]([0-9a-fk-orA-FK-OR])")


def render_minecraft(widget, lines):
    """Disegna le righe con codici &x dentro un tk.Text (sola lettura)."""
    widget.config(state="normal")
    widget.delete("1.0", "end")
    created = set()

    def tag_for(color, b, i, u, s):
        name = "t_%s_%d%d%d%d" % (color, b, i, u, s)
        if name not in created:
            weight = "bold" if b else "normal"
            slant = "italic" if i else "roman"
            widget.tag_configure(
                name, foreground=MC_COLORS[color],
                font=("Consolas", 11, weight, slant),
                underline=bool(u), overstrike=bool(s),
            )
            created.add(name)
        return name

    for ln, line in enumerate(lines):
        color, b, i, u, s = "f", 0, 0, 0, 0
        pos = 0
        for m in _CODE_RE.finditer(line):
            chunk = line[pos:m.start()]
            if chunk:
                widget.insert("end", chunk, tag_for(color, b, i, u, s))
            code = m.group(1).lower()
            if code in MC_COLORS:
                color, b, i, u, s = code, 0, 0, 0, 0
            elif code == "l":
                b = 1
            elif code == "o":
                i = 1
            elif code == "n":
                u = 1
            elif code == "m":
                s = 1
            elif code == "r":
                color, b, i, u, s = "f", 0, 0, 0, 0
            pos = m.end()
        tail = line[pos:]
        if tail:
            widget.insert("end", tail, tag_for(color, b, i, u, s))
        if ln < len(lines) - 1:
            widget.insert("end", "\n")
    widget.config(state="disabled")


def text_lines(widget):
    """Righe di un tk.Text, senza righe vuote in coda."""
    lines = widget.get("1.0", "end-1c").split("\n")
    while lines and lines[-1].strip() == "":
        lines.pop()
    return lines


def set_text(widget, lines):
    widget.delete("1.0", "end")
    widget.insert("1.0", "\n".join(lines))


# --------------------------------------------------------------------------
#  Dialog per gli item custom delle ricompense
# --------------------------------------------------------------------------

class ItemDialog(tk.Toplevel):
    def __init__(self, parent, key="", data=None, items=()):
        super().__init__(parent)
        self.title("Item ricompensa personalizzato")
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        data = data or {}

        frm = ttk.Frame(self, padding=12)
        frm.grid(sticky="nsew")

        self.v_key = tk.StringVar(value=key)
        self.v_item = tk.StringVar(value=str(data.get("item", "")))
        self.v_amount = tk.StringVar(value=str(data.get("amount", 1)))
        self.v_name = tk.StringVar(value=str(data.get("name", "")))
        self.v_cmd = tk.StringVar(value=str(data.get("custom-model-data", "")))

        def row(r, label, widget):
            ttk.Label(frm, text=label).grid(row=r, column=0, sticky="nw", pady=3, padx=(0, 10))
            widget.grid(row=r, column=1, sticky="ew", pady=3)

        row(0, "Chiave (id interno)", ttk.Entry(frm, textvariable=self.v_key, width=34))
        row(1, "Item (Material)", ttk.Combobox(frm, textvariable=self.v_item, values=list(items), width=32))
        row(2, "Quantita'", ttk.Entry(frm, textvariable=self.v_amount, width=10))
        row(3, "Nome", ttk.Entry(frm, textvariable=self.v_name, width=34))

        self.t_lore = tk.Text(frm, width=36, height=4)
        row(4, "Lore (una riga per riga)", self.t_lore)
        self.t_ench = tk.Text(frm, width=36, height=3)
        row(5, "Enchantments (es. DAMAGE_ALL:1)", self.t_ench)
        self.t_flags = tk.Text(frm, width=36, height=2)
        row(6, "Flags (es. HIDE_ENCHANTS)", self.t_flags)
        row(7, "custom-model-data", ttk.Entry(frm, textvariable=self.v_cmd, width=10))

        set_text(self.t_lore, [str(x) for x in data.get("lore", [])])
        set_text(self.t_ench, [str(x) for x in data.get("enchantments", [])])
        set_text(self.t_flags, [str(x) for x in data.get("flags", [])])

        btns = ttk.Frame(frm)
        btns.grid(row=8, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(btns, text="Annulla", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="OK", command=self.on_ok).pack(side="right")

        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()
        self.wait_visibility()
        self.focus_set()
        parent.wait_window(self)

    def on_ok(self):
        key = self.v_key.get().strip()
        item = self.v_item.get().strip()
        if not key or re.search(r"\s", key):
            messagebox.showerror("Errore", "La chiave e' obbligatoria e non puo' contenere spazi.", parent=self)
            return
        if not item:
            messagebox.showerror("Errore", "Indica l'item.", parent=self)
            return
        try:
            amount = int(self.v_amount.get().strip() or 1)
        except ValueError:
            messagebox.showerror("Errore", "La quantita' deve essere un intero.", parent=self)
            return
        d = {"item": item, "amount": amount}
        if self.v_name.get().strip():
            d["name"] = self.v_name.get()
        lore = text_lines(self.t_lore)
        if lore:
            d["lore"] = lore
        ench = [x.strip() for x in text_lines(self.t_ench) if x.strip()]
        if ench:
            d["enchantments"] = ench
        flags = [x.strip() for x in text_lines(self.t_flags) if x.strip()]
        if flags:
            d["flags"] = flags
        if self.v_cmd.get().strip():
            try:
                d["custom-model-data"] = int(self.v_cmd.get().strip())
            except ValueError:
                messagebox.showerror("Errore", "custom-model-data deve essere un intero.", parent=self)
                return
        self.result = (key, d)
        self.destroy()


# --------------------------------------------------------------------------
#  Applicazione principale
# --------------------------------------------------------------------------

class App(tk.Tk):
    def __init__(self, path=None):
        super().__init__()
        self.geometry("1200x780")
        self.minsize(1000, 660)

        self.path = None
        self.header = DEFAULT_HEADER
        self.extra_top = {}
        self.quests = {}
        self.current = None
        self.dirty = False
        self.loading = False
        self.focus_widget = None
        self.visible = []
        self.suggest = {}          # tipo -> set di oggetti visti nel file
        self.cond_orig = [{} for _ in range(MAX_CONDITIONS)]
        self.reward_items = {}
        self._backed_up = False

        self.status = tk.StringVar(value="")
        self.v_search = tk.StringVar()
        self.v_search.trace_add("write", lambda *a: self.refresh_list())

        self._build_toolbar()
        self._build_body()
        self._build_statusbar()

        self.bind("<Control-s>", lambda e: self.save())
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        if path is None and os.path.exists("quests.yml"):
            path = "quests.yml"
        if path and os.path.exists(path):
            self.open_file(path)
        else:
            self.after(200, self.ask_open)
        self.update_title()

    # ------------------------------------------------------------ UI build
    def _build_toolbar(self):
        bar = ttk.Frame(self, padding=(8, 6))
        bar.pack(fill="x")
        for text, cmd in [
            ("Apri...", self.ask_open),
            ("SALVA", self.save),
        ]:
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=2)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        for text, cmd in [
            ("NUOVA", self.new_quest),
            ("DUPLICA", self.duplicate_quest),
            ("ELIMINA", self.remove_quest),
        ]:
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=2)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(bar, text="IMPORT .YML", command=self.import_yml).pack(side="left", padx=2)
        ttk.Button(bar, text="EXPORT .YML", command=self.export_yml).pack(side="left", padx=2)

    def _build_body(self):
        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        # --- sinistra: lista missioni
        left = ttk.Frame(pw, padding=(0, 0, 6, 0))
        pw.add(left, weight=0)
        ttk.Label(left, text="Missioni").pack(anchor="w")
        ttk.Entry(left, textvariable=self.v_search).pack(fill="x", pady=(2, 4))
        lf = ttk.Frame(left)
        lf.pack(fill="both", expand=True)
        self.lb = tk.Listbox(lf, width=26, exportselection=False, activestyle="none")
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.lb.bind("<<ListboxSelect>>", self.on_select)
        self.lbl_count = ttk.Label(left, text="")
        self.lbl_count.pack(anchor="w", pady=(4, 0))

        # --- destra: notebook
        right = ttk.Frame(pw)
        pw.add(right, weight=1)
        self.nb = ttk.Notebook(right)
        self.nb.pack(fill="both", expand=True)

        self.tab_general = ttk.Frame(self.nb, padding=12)
        self.tab_display = ttk.Frame(self.nb, padding=12)
        self.tab_rewards = ttk.Frame(self.nb, padding=12)
        self.tab_cond = ttk.Frame(self.nb, padding=12)
        self.nb.add(self.tab_general, text="  Generale  ")
        self.nb.add(self.tab_display, text="  Aspetto (GUI)  ")
        self.nb.add(self.tab_rewards, text="  Ricompense  ")
        self.nb.add(self.tab_cond, text="  Condizioni  ")

        self._build_general()
        self._build_display()
        self._build_rewards()
        self._build_conditions()

    def _build_statusbar(self):
        ttk.Label(self, textvariable=self.status, anchor="w", padding=(10, 2)).pack(fill="x")

    # helper widget factory ------------------------------------------------
    def track(self, w):
        w.bind("<FocusIn>", lambda e, w=w: setattr(self, "focus_widget", w), add="+")
        return w

    def make_text(self, parent, height, **kw):
        frame = ttk.Frame(parent)
        t = tk.Text(frame, height=height, undo=True, wrap="word", width=kw.pop("width", 40), **kw)
        sb = ttk.Scrollbar(frame, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        t.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        t.bind("<KeyRelease>", lambda e: self.touch())
        self.track(t)
        return frame, t

    def make_preview(self, parent, height):
        t = tk.Text(parent, height=height, width=40, bg="#1a0b2e", relief="flat",
                    state="disabled", wrap="word", cursor="arrow")
        return t

    def palette(self, parent):
        wrap = ttk.Frame(parent)
        row = ttk.Frame(wrap)
        row.pack(anchor="w")
        for c, hexcol in MC_COLORS.items():
            lab = tk.Label(row, text="&" + c, fg=hexcol if c != "0" else "#FFFFFF",
                           bg="#1a0b2e" if c != "0" else "#000000",
                           font=("Consolas", 10, "bold"), padx=3, pady=1, cursor="hand2")
            lab.pack(side="left", padx=1)
            lab.bind("<Button-1>", lambda e, c=c: self.insert_code("&" + c))
        row2 = ttk.Frame(wrap)
        row2.pack(anchor="w", pady=(3, 0))
        for code, label, font in [
            ("&l", "&l grassetto", ("TkDefaultFont", 9, "bold")),
            ("&o", "&o corsivo", ("TkDefaultFont", 9, "italic")),
            ("&n", "&n sottolineato", ("TkDefaultFont", 9, "underline")),
            ("&m", "&m barrato", ("TkDefaultFont", 9, "overstrike")),
            ("&r", "&r reset", ("TkDefaultFont", 9)),
        ]:
            lab = tk.Label(row2, text=label, font=font, cursor="hand2", padx=4)
            lab.pack(side="left", padx=2)
            lab.bind("<Button-1>", lambda e, code=code: self.insert_code(code))
        return wrap

    def insert_code(self, code):
        w = self.focus_widget
        if w is None or not w.winfo_exists():
            self.status.set("Clicca prima in un campo di testo, poi sul codice colore.")
            return
        try:
            w.insert("insert", code)
        except tk.TclError:
            return
        w.focus_set()
        self.touch()

    # --------------------------------------------------------- tab Generale
    def _build_general(self):
        f = self.tab_general
        f.columnconfigure(1, weight=1)
        f.columnconfigure(3, weight=1)

        self.v_name = tk.StringVar()
        self.v_enable = tk.BooleanVar()
        self.v_category = tk.StringVar()
        self.v_repeatable = tk.StringVar()
        self.v_guiview = tk.BooleanVar()
        self.v_community = tk.BooleanVar()

        def lab(r, t, c=0):
            ttk.Label(f, text=t).grid(row=r, column=c, sticky="nw", pady=5, padx=(0, 8))

        lab(0, "Nome (label):")
        e = ttk.Entry(f, textvariable=self.v_name)
        e.grid(row=0, column=1, sticky="ew", pady=5)
        e.bind("<KeyRelease>", lambda ev: self.touch())

        lab(1, "Abilitata:")
        ttk.Checkbutton(f, variable=self.v_enable, command=self.touch).grid(row=1, column=1, sticky="w")

        lab(2, "Categoria:")
        e = ttk.Entry(f, textvariable=self.v_category)
        e.grid(row=2, column=1, sticky="ew", pady=5)
        e.bind("<KeyRelease>", lambda ev: self.touch())

        lab(3, "Ripetibile (secondi, 0 = no):")
        e = ttk.Entry(f, textvariable=self.v_repeatable, width=12)
        e.grid(row=3, column=1, sticky="w", pady=5)
        e.bind("<KeyRelease>", lambda ev: self.touch())

        lab(4, "Visibile nella GUI di default:")
        ttk.Checkbutton(f, variable=self.v_guiview, command=self.touch).grid(row=4, column=1, sticky="w")

        lab(5, "Community quest:")
        ttk.Checkbutton(f, variable=self.v_community, command=self.touch).grid(row=5, column=1, sticky="w")

        lab(6, "Disabilita nei mondi\n(uno per riga):")
        fr, self.t_worlds = self.make_text(f, 4, width=30)
        fr.grid(row=6, column=1, sticky="ew", pady=5)

        lab(7, "Comandi al timeout\n(uno per riga):")
        fr, self.t_timeout = self.make_text(f, 4, width=30)
        fr.grid(row=7, column=1, sticky="ew", pady=5)

        ttk.Label(f, text="Sblocca dopo aver completato:").grid(row=0, column=2, columnspan=2, sticky="w", padx=(24, 0))
        uf = ttk.Frame(f)
        uf.grid(row=1, column=2, columnspan=2, rowspan=6, sticky="nsew", padx=(24, 0))
        self.lb_unlock = tk.Listbox(uf, selectmode="multiple", exportselection=False, height=14)
        usb = ttk.Scrollbar(uf, orient="vertical", command=self.lb_unlock.yview)
        self.lb_unlock.configure(yscrollcommand=usb.set)
        self.lb_unlock.pack(side="left", fill="both", expand=True)
        usb.pack(side="right", fill="y")
        self.lb_unlock.bind("<<ListboxSelect>>", lambda e: self.touch())
        ttk.Label(f, text="Nessuna selezione = sempre sbloccata (scrive 'none').",
                  foreground="#666").grid(row=7, column=2, columnspan=2, sticky="nw", padx=(24, 0))

    # ------------------------------------------------------------ tab Display
    def _build_display(self):
        f = self.tab_display
        f.columnconfigure(1, weight=1)
        self.v_ditem = tk.StringVar()
        self.v_title = tk.StringVar()

        ttk.Label(f, text="Item GUI:").grid(row=0, column=0, sticky="w", pady=5, padx=(0, 8))
        self.cb_ditem = ttk.Combobox(f, textvariable=self.v_ditem, values=COMMON_ITEMS)
        self.cb_ditem.grid(row=0, column=1, sticky="ew", pady=5)
        self.cb_ditem.bind("<KeyRelease>", lambda e: self.touch())
        self.cb_ditem.bind("<<ComboboxSelected>>", lambda e: self.touch())

        ttk.Label(f, text="Titolo:").grid(row=1, column=0, sticky="w", pady=5, padx=(0, 8))
        e = ttk.Entry(f, textvariable=self.v_title)
        e.grid(row=1, column=1, sticky="ew", pady=5)
        e.bind("<KeyRelease>", lambda ev: self.touch())
        self.track(e)
        self.e_title = e

        ttk.Label(f, text="Lore:\n(%p<n>% = progresso\ncondizione n)").grid(row=2, column=0, sticky="nw", pady=5, padx=(0, 8))
        fr, self.t_lore = self.make_text(f, 9, width=50)
        fr.grid(row=2, column=1, sticky="nsew", pady=5)
        f.rowconfigure(2, weight=1)

        self.palette(f).grid(row=3, column=1, sticky="w", pady=6)

        ttk.Label(f, text="Anteprima:").grid(row=4, column=0, sticky="nw", pady=5, padx=(0, 8))
        self.pv_display = self.make_preview(f, 9)
        self.pv_display.grid(row=4, column=1, sticky="nsew", pady=5)
        f.rowconfigure(4, weight=1)

    # ----------------------------------------------------------- tab Rewards
    def _build_rewards(self):
        f = self.tab_rewards
        f.columnconfigure(1, weight=1)
        f.columnconfigure(3, weight=1)
        self.v_money = tk.StringVar()
        self.v_exp = tk.StringVar()
        self.v_ritem = tk.StringVar()

        def lab(r, t, c=0, **kw):
            ttk.Label(f, text=t).grid(row=r, column=c, sticky="nw", pady=5, padx=(0, 8), **kw)

        lab(0, "Money:")
        e = ttk.Entry(f, textvariable=self.v_money, width=14)
        e.grid(row=0, column=1, sticky="w", pady=5)
        e.bind("<KeyRelease>", lambda ev: self.touch())
        lab(1, "Exp:")
        e = ttk.Entry(f, textvariable=self.v_exp, width=14)
        e.grid(row=1, column=1, sticky="w", pady=5)
        e.bind("<KeyRelease>", lambda ev: self.touch())
        lab(2, "Item (es. APPLE 1):")
        e = ttk.Entry(f, textvariable=self.v_ritem, width=24)
        e.grid(row=2, column=1, sticky="w", pady=5)
        e.bind("<KeyRelease>", lambda ev: self.touch())

        lab(3, "Messaggio\nricompensa:")
        fr, self.t_rmsg = self.make_text(f, 5, width=40)
        fr.grid(row=3, column=1, sticky="nsew", pady=5)

        lab(4, "Comandi\n(%player% = nome):")
        fr, self.t_cmds = self.make_text(f, 6, width=40)
        fr.grid(row=4, column=1, sticky="nsew", pady=5)
        f.rowconfigure(3, weight=1)
        f.rowconfigure(4, weight=1)

        # colonna destra: items custom + anteprima messaggio
        ttk.Label(f, text="Item personalizzati (rewards.items):").grid(row=0, column=2, columnspan=2, sticky="w", padx=(24, 0))
        rf = ttk.Frame(f)
        rf.grid(row=1, column=2, columnspan=2, rowspan=3, sticky="nsew", padx=(24, 0))
        self.lb_items = tk.Listbox(rf, height=7, exportselection=False)
        self.lb_items.pack(fill="both", expand=True)
        self.lb_items.bind("<Double-Button-1>", lambda e: self.edit_reward_item())
        bf = ttk.Frame(rf)
        bf.pack(fill="x", pady=4)
        ttk.Button(bf, text="Aggiungi", command=self.add_reward_item).pack(side="left", padx=(0, 4))
        ttk.Button(bf, text="Modifica", command=self.edit_reward_item).pack(side="left", padx=4)
        ttk.Button(bf, text="Rimuovi", command=self.remove_reward_item).pack(side="left", padx=4)

        self.palette(f).grid(row=4, column=2, columnspan=2, sticky="nw", padx=(24, 0), pady=(10, 0))
        ttk.Label(f, text="Anteprima messaggio:").grid(row=5, column=2, columnspan=2, sticky="w", padx=(24, 0))
        self.pv_reward = self.make_preview(f, 5)
        self.pv_reward.grid(row=6, column=2, columnspan=2, sticky="nsew", padx=(24, 0))
        f.rowconfigure(6, weight=1)

    # ------------------------------------------------------- tab Conditions
    def _build_conditions(self):
        f = self.tab_cond
        for c, w in [(2, 1), (3, 1)]:
            f.columnconfigure(c, weight=w)
        hdr = [("#", 0), ("Tipo", 1), ("Oggetto", 2), ("Quantita'", 3), ("Rimuovi item", 4)]
        for t, c in hdr:
            ttk.Label(f, text=t, font=("TkDefaultFont", 10, "bold")).grid(row=0, column=c, sticky="w", padx=4, pady=(0, 6))

        self.cond_type = []
        self.cond_obj = []
        self.cond_amount = []
        self.cond_remove = []
        for i in range(MAX_CONDITIONS):
            ttk.Label(f, text=str(i + 1)).grid(row=i + 1, column=0, padx=4, pady=3, sticky="w")
            vt = tk.StringVar(value="-")
            cb = ttk.Combobox(f, textvariable=vt, values=["-"] + MISSION_TYPES, width=14)
            cb.grid(row=i + 1, column=1, padx=4, pady=3, sticky="w")
            cb.bind("<<ComboboxSelected>>", lambda e, i=i: self.on_cond_type(i))
            cb.bind("<FocusOut>", lambda e, i=i: self.on_cond_type(i, touch=False))
            vo = tk.StringVar()
            co = ttk.Combobox(f, textvariable=vo, width=28)
            co.grid(row=i + 1, column=2, padx=4, pady=3, sticky="ew")
            co.bind("<KeyRelease>", lambda e: self.touch())
            co.bind("<<ComboboxSelected>>", lambda e: self.touch())
            va = tk.StringVar()
            ea = ttk.Entry(f, textvariable=va, width=10)
            ea.grid(row=i + 1, column=3, padx=4, pady=3, sticky="w")
            ea.bind("<KeyRelease>", lambda e: self.touch())
            vr = tk.BooleanVar()
            ck = ttk.Checkbutton(f, variable=vr, command=self.touch)
            ck.grid(row=i + 1, column=4, padx=4, pady=3, sticky="w")
            self.cond_type.append((vt, cb))
            self.cond_obj.append((vo, co))
            self.cond_amount.append(va)
            self.cond_remove.append(vr)

        self.lbl_hint = ttk.Label(f, text="", foreground="#666", wraplength=700, justify="left")
        self.lbl_hint.grid(row=MAX_CONDITIONS + 1, column=0, columnspan=5, sticky="w", pady=(10, 0))
        ttk.Label(f, text="Le condizioni vuote ('-') vengono ignorate. 'Rimuovi item' serve per il tipo inventory.",
                  foreground="#666").grid(row=MAX_CONDITIONS + 2, column=0, columnspan=5, sticky="w", pady=(4, 0))

    def on_cond_type(self, i, touch=True):
        vt, _ = self.cond_type[i]
        vo, co = self.cond_obj[i]
        t = vt.get().strip()
        sugg = sorted(self.suggest.get(t, []))
        co["values"] = sugg
        if sugg:
            self.lbl_hint.config(text="Oggetti gia' usati nel file per '%s': %s" % (t, ", ".join(sugg[:20])))
        else:
            self.lbl_hint.config(text="")
        if touch:
            self.touch()

    # ------------------------------------------------------------ utilities
    def touch(self):
        if self.loading:
            return
        self.dirty = True
        self.update_title()
        self.update_previews()

    def update_previews(self):
        lines = [self.v_title.get()] + text_lines(self.t_lore)
        render_minecraft(self.pv_display, lines)
        render_minecraft(self.pv_reward, text_lines(self.t_rmsg))

    def update_title(self):
        name = os.path.basename(self.path) if self.path else "(nessun file)"
        self.title("SmartQuests Editor - %s%s" % (name, " *" if self.dirty else ""))

    def rebuild_suggestions(self):
        self.suggest = {}
        items = set(COMMON_ITEMS)
        for q in self.quests.values():
            for c in conditions_of(q):
                t = str(c.get("type", ""))
                o = str(c.get("object", ""))
                if t and o:
                    self.suggest.setdefault(t, set()).add(o)
            it = (q.get("display") or {}).get("item")
            if it:
                items.add(str(it))
        self.cb_ditem["values"] = sorted(items)
        self.all_items = sorted(items)

    # ------------------------------------------------------------ lista
    def refresh_list(self, select=None):
        needle = self.v_search.get().strip().lower()
        self.visible = [n for n in self.quests if needle in n.lower()]
        self.lb.delete(0, "end")
        for i, n in enumerate(self.visible):
            self.lb.insert("end", n)
            if self.quests[n].get("enable") is False:
                self.lb.itemconfig(i, fg="#999999")
        self.lbl_count.config(text="%d missioni" % len(self.quests))
        target = select or self.current
        if target in self.visible:
            idx = self.visible.index(target)
            self.lb.selection_clear(0, "end")
            self.lb.selection_set(idx)
            self.lb.see(idx)

    def on_select(self, _=None):
        sel = self.lb.curselection()
        if not sel:
            return
        name = self.visible[sel[0]]
        if name == self.current:
            return
        if not self.commit():
            self.refresh_list(select=self.current)
            return
        self.load_quest(name)

    # ------------------------------------------------------------ load form
    def load_quest(self, name):
        self.loading = True
        try:
            self.current = name
            q = self.quests[name]
            disp = q.get("display") or {}
            rew = q.get("rewards") or {}

            self.v_name.set(name)
            self.v_enable.set(bool(q.get("enable", True)))
            self.v_category.set(str(q.get("category", "")))
            self.v_repeatable.set(str(q.get("repeatable", 0)))
            self.v_guiview.set(bool(q.get("gui-view-default", True)))
            self.v_community.set(bool(q.get("community-quest", False)))
            set_text(self.t_worlds, [str(x) for x in (q.get("disable-worlds") or [])])
            set_text(self.t_timeout, [str(x) for x in (q.get("timeout") or [])])

            self.lb_unlock.delete(0, "end")
            others = [n for n in self.quests if n != name]
            for n in others:
                self.lb_unlock.insert("end", n)
            for u in unlock_list(q):
                if u in others:
                    self.lb_unlock.selection_set(others.index(u))

            self.v_ditem.set(str(disp.get("item", "")))
            self.v_title.set(str(disp.get("title", "")))
            set_text(self.t_lore, [str(x) for x in (disp.get("lore") or [])])

            self.v_money.set(str(rew.get("money", 0)))
            self.v_exp.set(str(rew.get("exp", 0)))
            self.v_ritem.set(str(rew.get("item", "")))
            set_text(self.t_rmsg, [str(x) for x in (rew.get("message") or [])])
            set_text(self.t_cmds, [str(x) for x in (rew.get("commands") or [])])
            self.reward_items = copy.deepcopy(rew.get("items") or {})
            self.refresh_reward_items()

            conds = conditions_of(q)
            self.cond_orig = [{} for _ in range(MAX_CONDITIONS)]
            for i in range(MAX_CONDITIONS):
                vt, _ = self.cond_type[i]
                vo, co = self.cond_obj[i]
                if i < len(conds):
                    c = conds[i]
                    self.cond_orig[i] = c
                    vt.set(str(c.get("type", "-")))
                    vo.set(str(c.get("object", "")))
                    self.cond_amount[i].set(str(c.get("amount", "")))
                    self.cond_remove[i].set(bool(c.get("remove-item", False)))
                    co["values"] = sorted(self.suggest.get(str(c.get("type", "")), []))
                else:
                    vt.set("-")
                    vo.set("")
                    self.cond_amount[i].set("")
                    self.cond_remove[i].set(False)
                    co["values"] = []
            self.lbl_hint.config(text="")
        finally:
            self.loading = False
        self.update_previews()
        self.refresh_list(select=name)
        self.status.set("Missione '%s' caricata." % name)

    # ------------------------------------------------------------ collect
    def collect_form(self):
        old = self.quests.get(self.current, {})
        name = self.v_name.get().strip()
        if not name:
            raise ValueError("Il nome della missione non puo' essere vuoto.")
        if re.search(r"\s", name):
            raise ValueError("Il nome della missione non puo' contenere spazi (viene usato nei comandi).")
        if name != self.current and name in self.quests:
            raise ValueError("Esiste gia' una missione chiamata '%s'." % name)

        try:
            repeatable = int(self.v_repeatable.get().strip() or 0)
        except ValueError:
            raise ValueError("'Ripetibile' deve essere un intero (secondi, 0 = disattivato).")

        others = [n for n in self.quests if n != self.current]
        unlock = [others[i] for i in self.lb_unlock.curselection() if i < len(others)]

        fresh = {
            "enable": bool(self.v_enable.get()),
            "unlockmission": unlock if unlock else "none",
            "category": self.v_category.get().strip(),
            "repeatable": repeatable,
            "gui-view-default": bool(self.v_guiview.get()),
            "community-quest": bool(self.v_community.get()),
            "disable-worlds": [w.strip() for w in text_lines(self.t_worlds) if w.strip()],
        }

        disp_new = {
            "item": self.v_ditem.get().strip(),
            "title": self.v_title.get(),
            "lore": text_lines(self.t_lore),
        }
        disp = copy.deepcopy(old.get("display") or {})
        disp.update(disp_new)
        fresh["display"] = self.ordered(disp, DISPLAY_KEY_ORDER)

        rew = copy.deepcopy(old.get("rewards") or {})
        rew["message"] = text_lines(self.t_rmsg)
        rew["commands"] = [c for c in text_lines(self.t_cmds) if c.strip()]
        rew["money"] = parse_number(self.v_money.get(), "Money")
        rew["exp"] = parse_number(self.v_exp.get(), "Exp")
        if self.v_ritem.get().strip():
            rew["item"] = self.v_ritem.get().strip()
        else:
            rew.pop("item", None)
        if self.reward_items:
            rew["items"] = copy.deepcopy(self.reward_items)
        else:
            rew.pop("items", None)
        fresh["rewards"] = self.ordered(rew, REWARDS_KEY_ORDER)

        timeout = [c for c in text_lines(self.t_timeout) if c.strip()]
        if timeout:
            fresh["timeout"] = timeout

        mission = {}
        n = 0
        for i in range(MAX_CONDITIONS):
            t = self.cond_type[i][0].get().strip()
            if t in ("", "-"):
                continue
            n += 1
            c = copy.deepcopy(self.cond_orig[i])
            c["type"] = t
            c["object"] = self.cond_obj[i][0].get().strip()
            amt = self.cond_amount[i].get().strip()
            try:
                c["amount"] = int(amt) if amt != "" else 1
            except ValueError:
                try:
                    c["amount"] = float(amt.replace(",", "."))
                except ValueError:
                    raise ValueError("Condizione %d: la quantita' deve essere un numero." % (i + 1))
            if self.cond_remove[i].get() or "remove-item" in c:
                c["remove-item"] = bool(self.cond_remove[i].get())
            mission[str(n)] = self.ordered(c, ["type", "object", "amount", "remove-item"])
        fresh["mission"] = mission

        result = self.ordered(fresh, QUEST_KEY_ORDER)
        # conserva chiavi sconosciute della missione originale
        for k, v in old.items():
            if k not in result:
                result[k] = copy.deepcopy(v)
        return name, result

    @staticmethod
    def ordered(d, order):
        out = {k: d[k] for k in order if k in d}
        for k, v in d.items():
            if k not in out:
                out[k] = v
        return out

    def commit(self):
        """Riporta il form dentro self.quests. False se ci sono errori."""
        if self.current is None or self.loading:
            return True
        try:
            name, q = self.collect_form()
        except ValueError as e:
            messagebox.showerror("Dati non validi", str(e))
            return False
        old = self.quests[self.current]
        renamed = name != self.current
        if q != old or renamed:
            if renamed:
                rebuilt = {}
                for k, v in self.quests.items():
                    rebuilt[name if k == self.current else k] = q if k == self.current else v
                # aggiorna i riferimenti in unlockmission
                for other, oq in rebuilt.items():
                    ul = unlock_list(oq)
                    if self.current in ul:
                        oq["unlockmission"] = [name if x == self.current else x for x in ul]
                self.quests = rebuilt
                self.current = name
                self.status.set("Missione rinominata in '%s' (riferimenti aggiornati)." % name)
            else:
                self.quests[self.current] = q
            self.dirty = True
            self.rebuild_suggestions()
            self.refresh_list(select=self.current)
            self.update_title()
        return True

    # ------------------------------------------------------------ rewards items
    def refresh_reward_items(self):
        self.lb_items.delete(0, "end")
        for k, v in self.reward_items.items():
            self.lb_items.insert("end", "%s  -  %s x%s" % (k, v.get("item", "?"), v.get("amount", 1)))

    def add_reward_item(self):
        dlg = ItemDialog(self, items=getattr(self, "all_items", COMMON_ITEMS))
        if dlg.result:
            key, data = dlg.result
            if key in self.reward_items:
                messagebox.showerror("Errore", "Esiste gia' un item con chiave '%s'." % key)
                return
            self.reward_items[key] = data
            self.refresh_reward_items()
            self.touch()

    def edit_reward_item(self):
        sel = self.lb_items.curselection()
        if not sel:
            return
        key = list(self.reward_items.keys())[sel[0]]
        dlg = ItemDialog(self, key, self.reward_items[key], getattr(self, "all_items", COMMON_ITEMS))
        if dlg.result:
            nk, data = dlg.result
            rebuilt = {}
            for k, v in self.reward_items.items():
                if k == key:
                    rebuilt[nk] = data
                else:
                    rebuilt[k] = v
            self.reward_items = rebuilt
            self.refresh_reward_items()
            self.touch()

    def remove_reward_item(self):
        sel = self.lb_items.curselection()
        if not sel:
            return
        key = list(self.reward_items.keys())[sel[0]]
        del self.reward_items[key]
        self.refresh_reward_items()
        self.touch()

    # ------------------------------------------------------------ azioni missioni
    def new_quest(self):
        if not self.commit():
            return
        name = simpledialog.askstring("Nuova missione", "Nome (label) della nuova missione:", parent=self)
        if not name:
            return
        name = name.strip()
        if re.search(r"\s", name) or not name:
            messagebox.showerror("Errore", "Il nome non puo' contenere spazi.")
            return
        if name in self.quests:
            messagebox.showerror("Errore", "Esiste gia' una missione con questo nome.")
            return
        self.quests[name] = new_quest_template(name)
        self.dirty = True
        self.rebuild_suggestions()
        self.load_quest(name)
        self.update_title()

    def duplicate_quest(self):
        if self.current is None or not self.commit():
            return
        base = self.current + "_copy"
        name = simpledialog.askstring("Duplica missione", "Nome della copia:", initialvalue=base, parent=self)
        if not name:
            return
        name = name.strip()
        if re.search(r"\s", name) or not name:
            messagebox.showerror("Errore", "Il nome non puo' contenere spazi.")
            return
        if name in self.quests:
            messagebox.showerror("Errore", "Esiste gia' una missione con questo nome.")
            return
        self.quests[name] = copy.deepcopy(self.quests[self.current])
        self.dirty = True
        self.load_quest(name)
        self.update_title()

    def remove_quest(self):
        if self.current is None:
            return
        if not messagebox.askyesno("Elimina", "Eliminare la missione '%s'?" % self.current):
            return
        gone = self.current
        del self.quests[gone]
        cleaned = []
        for n, q in self.quests.items():
            ul = unlock_list(q)
            if gone in ul:
                ul.remove(gone)
                q["unlockmission"] = ul if ul else "none"
                cleaned.append(n)
        self.dirty = True
        self.current = None
        self.rebuild_suggestions()
        self.refresh_list()
        if self.quests:
            self.load_quest(next(iter(self.quests)))
        else:
            self.refresh_list()
        msg = "Missione '%s' eliminata." % gone
        if cleaned:
            msg += " Rimossa da unlockmission di: " + ", ".join(cleaned)
        self.status.set(msg)
        self.update_title()

    # ------------------------------------------------------------ file
    def confirm_discard(self):
        if not self.dirty:
            return True
        r = messagebox.askyesnocancel("Modifiche non salvate", "Salvare le modifiche prima di continuare?")
        if r is None:
            return False
        if r:
            return self.save()
        return True

    def ask_open(self):
        if self.quests and self.commit() is False:
            return
        if not self.confirm_discard():
            return
        p = filedialog.askopenfilename(
            title="Apri quests.yml",
            filetypes=[("File YAML", "*.yml *.yaml"), ("Tutti i file", "*.*")])
        if p:
            self.open_file(p)

    def open_file(self, path):
        try:
            header, quests, extra = read_quests_file(path)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Errore di lettura", "%s" % e)
            return
        self.path = path
        self.header = header or DEFAULT_HEADER
        self.quests = quests
        self.extra_top = extra
        self.dirty = False
        self.current = None
        self._backed_up = False
        self.rebuild_suggestions()
        self.refresh_list()
        if self.quests:
            self.load_quest(next(iter(self.quests)))
        self.status.set("Aperto %s (%d missioni)." % (path, len(self.quests)))
        self.update_title()

    def validate(self):
        problems = []
        for n, q in self.quests.items():
            for u in unlock_list(q):
                if u not in self.quests:
                    problems.append("'%s': unlockmission punta a '%s' che non esiste." % (n, u))
            if not conditions_of(q):
                problems.append("'%s': nessuna condizione in 'mission'." % n)
        return problems

    def save(self):
        if not self.commit():
            return False
        if not self.path:
            return self.save_as()
        problems = self.validate()
        if problems:
            more = "\n... e altri %d" % (len(problems) - 12) if len(problems) > 12 else ""
            if not messagebox.askyesno(
                    "Avvisi", "\n".join(problems[:12]) + more + "\n\nSalvare comunque?"):
                return False
        return self._write(self.path)

    def save_as(self):
        p = filedialog.asksaveasfilename(
            title="Salva con nome", defaultextension=".yml",
            filetypes=[("File YAML", "*.yml *.yaml")])
        if not p:
            return False
        self.path = p
        self._backed_up = False
        return self._write(p)

    def _write(self, path):
        try:
            if os.path.exists(path) and not self._backed_up:
                shutil.copy2(path, path + ".bak")
                self._backed_up = True
            write_text_atomic(path, dump_quests(self.quests, self.header, self.extra_top))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Errore di scrittura", str(e))
            return False
        self.dirty = False
        self.update_title()
        self.status.set("Salvato in %s." % path)
        return True

    def import_yml(self):
        if not self.commit():
            return
        p = filedialog.askopenfilename(
            title="Importa missioni da .yml",
            filetypes=[("File YAML", "*.yml *.yaml"), ("Tutti i file", "*.*")])
        if not p:
            return
        try:
            _, imported, _ = read_quests_file(p)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Errore di lettura", str(e))
            return
        r = messagebox.askyesnocancel(
            "Importa",
            "Trovate %d missioni.\n\nSI = unisci a quelle esistenti (le omonime vengono sovrascritte)\n"
            "NO = sostituisci tutte le missioni attuali" % len(imported))
        if r is None:
            return
        if r:
            self.quests.update(imported)
        else:
            self.quests = imported
        self.dirty = True
        self.current = None
        self.rebuild_suggestions()
        self.refresh_list()
        if self.quests:
            self.load_quest(next(iter(self.quests)))
        self.update_title()
        self.status.set("Importate %d missioni da %s." % (len(imported), os.path.basename(p)))

    def export_yml(self):
        if not self.commit():
            return
        p = filedialog.asksaveasfilename(
            title="Esporta .yml", defaultextension=".yml",
            filetypes=[("File YAML", "*.yml *.yaml")])
        if not p:
            return
        try:
            write_text_atomic(p, dump_quests(self.quests, self.header, self.extra_top))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Errore di scrittura", str(e))
            return
        self.status.set("Esportato in %s." % p)

    def on_close(self):
        if self.quests and self.commit() is False:
            return
        if self.confirm_discard():
            self.destroy()


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else None
    App(path).mainloop()


if __name__ == "__main__":
    main()