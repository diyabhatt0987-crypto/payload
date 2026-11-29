"""PayloadLab desktop interface.

Run: python gui.py
Keep the payloadlab, ui and advanced packages alongside this file.
Core features use the standard library; optional YARA uses requirements.txt.
"""

import argparse
import json
import sys
import os
import queue
import threading
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, font as tkfont

from payloadlab import api as lab

from ui import theme
from ui.theme import COLORS, BUTTON_TONES
from ui.widgets import RoundedButton, CodeEditor, ScrollableTab, StatusPanel
from ui.model import LabModel
from ui.evidence import EvidenceScreen
from ui.capture import window_capture_job

# Compatibility access for callers that previously used gui.resolve_fonts.
resolve_fonts = theme.resolve_fonts

def __getattr__(name):
    if name in {"FONT_FAMILY", "HEADING_FAMILY", "UI_FONT", "BUTTON_FONT", "CODE_FONT"}:
        return getattr(theme, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def enable_native_dpi():
    """Opt this process into sharp Windows rendering before any Tk windows exist."""
    if os.name != "nt":
        return False
    import ctypes
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        setter = user32.SetProcessDpiAwarenessContext
        setter.argtypes = [ctypes.c_void_p]
        setter.restype = ctypes.c_bool
        if setter(ctypes.c_void_p(-4)):
            return True
        if ctypes.get_last_error() == 5:
            return False  # A manifest or host already selected an awareness mode.
    except (AttributeError, OSError):
        pass
    try:
        setter = ctypes.windll.shcore.SetProcessDpiAwareness
        setter.argtypes = [ctypes.c_int]
        setter.restype = ctypes.c_long
        result = setter(2)
        if result == 0:
            return True
        if result in (-2147024891, 0x80070005):
            return False
    except (AttributeError, OSError):
        pass
    try:
        return bool(ctypes.windll.user32.SetProcessDPIAware())
    except (AttributeError, OSError):
        return False


class PayloadLabApp:
    """Desktop interface; workers do data work, Tk stays on its main thread."""

    METHOD_LABELS = lab.config.METHOD_LABELS
    EXPORTS = {
        "JSON report": ("json", ".json"),
        "HTML report": ("html", ".html"),
        "CSV comparison": ("csv", ".csv"),
        "Selected bundle": ("bundle", ".json"),
        "Selected output TXT": ("output", ".txt"),
        "Original input TXT": ("source", ".txt"),
        "Last decoded TXT": ("decoded", ".txt"),
        "Self-test JSON": ("self_test", ".json"),
    }

    def __init__(self, root, model=None, *, display_name=""):
        self.root = root
        self.display_name = display_name
        theme.resolve_fonts(root)
        self.model = model if model is not None else LabModel()
        self.controls, self.editors = [], []
        self.jobs = queue.Queue()
        self.busy = False
        self.closed = False
        self.close_pending = False
        self.poll_id = None
        self.worker = None
        self.layer_methods = []
        self.obf_bundle = None
        self.variant_index = 0
        self.history_rows, self.bundle_rows = {}, {}
        self.testing_mode = "comparison"
        self.testing_report = None
        self.displayed_self_test = None
        self.report_view_report = None
        self.latest_export = None
        self.enc_method = tk.StringVar(value="Base64")
        self.enc_key = tk.StringVar()
        self.enc_show_key = tk.BooleanVar(value=False)
        self.obf_method = tk.StringVar(value="Random insertion")
        self.obf_key = tk.StringVar()
        self.obf_show_key = tk.BooleanVar(value=False)
        self.chunk_size = tk.StringVar(value="3")
        self.noise_count = tk.StringVar(value="1")
        self.test_key = tk.StringVar(value="lab-key")
        self.keyword_mode = tk.StringVar(value="Sample defaults")
        self.export_kind = tk.StringVar(value="HTML report")
        self.bundle_key = tk.StringVar()
        self.bundle_show_key = tk.BooleanVar(value=False)
        self.bundle_path = tk.StringVar()
        self._configure_window()
        self._configure_style()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.request_close)
        self.root.bind("<Control-Return>", self._keyboard_action)
        self.root.bind("<Escape>", lambda event: self.root.focus_set())
        self.poll_id = self.root.after(60, self._poll_jobs)
        self.run_job("Loading saved experiment", self.model.load_latest, self._startup_loaded)

    def _configure_window(self):
        self.root.title("PayloadLab — Natural light")
        self.root.configure(bg=COLORS["bg"])
        width = min(1440, self.root.winfo_screenwidth() - 64)
        height = min(900, self.root.winfo_screenheight() - 110)
        self.root.geometry(f"{width}x{height}+24+20")
        self.root.minsize(min(1240, width), min(720, height))
        self.root.option_add("*Font", theme.UI_FONT)
        self.root.option_add("*TCombobox*Listbox.background", COLORS["input"])
        self.root.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", COLORS["hover"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", COLORS["accent"])
        icon = tk.PhotoImage(width=32, height=32)
        icon.put(COLORS["bg"], to=(0, 0, 32, 32))
        for color, box in [
            (BUTTON_TONES["blue"]["color"], (5, 5, 15, 15)),
            (BUTTON_TONES["purple"]["color"], (18, 5, 28, 15)),
            (BUTTON_TONES["teal"]["color"], (5, 18, 15, 28)),
            (BUTTON_TONES["amber"]["color"], (18, 18, 28, 28)),
        ]:
            icon.put(color, to=box)
        self.root.iconphoto(True, icon)
        self._icon = icon

    def _configure_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        line_height = tkfont.Font(root=self.root, font=theme.UI_FONT).metrics("linespace")
        style.configure(".", font=theme.UI_FONT, background=COLORS["panel"], foreground=COLORS["text"],
                        bordercolor=COLORS["border"], lightcolor=COLORS["border"], darkcolor=COLORS["border"])
        style.configure("TFrame", background=COLORS["bg"])
        style.configure("Panel.TFrame", background=COLORS["panel"])
        style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["text"])
        style.configure("Muted.TLabel", foreground=COLORS["muted"])
        style.configure("TNotebook", background=COLORS["bg"], borderwidth=0, tabmargins=(0, 5, 0, 0))
        style.configure("TNotebook.Tab", background=COLORS["panel"], foreground=COLORS["muted"],
                        padding=(20, 10), borderwidth=1, font=theme.BUTTON_FONT)
        style.map("TNotebook.Tab", background=[("selected", BUTTON_TONES["blue"]["color"]), ("active", COLORS["panel"])],
                  foreground=[("selected", "#ffffff"), ("active", COLORS["text"])],
                  padding=[("selected", (20, 10))], expand=[("selected", (0, 0, 0, 0))])
        style.configure("TEntry", fieldbackground=COLORS["input"], foreground=COLORS["text"],
                        bordercolor=COLORS["border"], insertcolor=COLORS["accent"], padding=6)
        style.map("TEntry", fieldbackground=[("disabled", COLORS["disabled"])],
                  foreground=[("disabled", COLORS["muted"])])
        style.configure("TCombobox", fieldbackground=COLORS["input"], foreground=COLORS["text"],
                        background=COLORS["panel"], arrowcolor=COLORS["accent"], padding=5)
        style.map("TCombobox", fieldbackground=[("disabled", COLORS["disabled"]), ("readonly", COLORS["input"])],
                  foreground=[("disabled", COLORS["muted"]), ("readonly", COLORS["text"])],
                  selectbackground=[("disabled", COLORS["disabled"]), ("readonly", COLORS["input"])],
                  selectforeground=[("disabled", COLORS["muted"]), ("readonly", COLORS["text"])],
                  arrowcolor=[("disabled", COLORS["muted"]), ("!disabled", COLORS["accent"])])
        style.configure("TCheckbutton", background=COLORS["bg"], foreground=COLORS["muted"], padding=3)
        style.map("TCheckbutton", background=[("active", COLORS["bg"])])
        style.configure("TPanedwindow", background=COLORS["border"])
        style.configure("Treeview", background=COLORS["input"], fieldbackground=COLORS["input"],
                        foreground=COLORS["text"], rowheight=max(30, line_height + 10), borderwidth=0)
        style.configure("Treeview.Heading", background="#eaf1e8", foreground=COLORS["text"],
                        padding=(10, 8), font=theme.BUTTON_FONT)
        style.map("Treeview", background=[("selected", COLORS["hover"])], foreground=[("selected", COLORS["text"])])
        style.map("Treeview.Heading", background=[("active", COLORS["hover"])])
        style.configure("Vertical.TScrollbar", background="#cbd6e5", troughcolor="#f1f5fa",
                        lightcolor="#cbd6e5", darkcolor="#cbd6e5", bordercolor=COLORS["panel"],
                        arrowcolor=COLORS["muted"], borderwidth=0)
        style.map("Vertical.TScrollbar", background=[("active", "#a8bbd2"), ("pressed", "#94abc7")])
        style.configure("Horizontal.TProgressbar", background=COLORS["accent"], troughcolor=COLORS["panel"], borderwidth=0)

    def _button(self, parent, text, command, width=130, primary=False, tone=None):
        tone = tone or ("blue" if primary else "neutral")
        button = RoundedButton(parent, text, lambda: self.guard(command), width=width,
                               height=30, primary=primary, tone=tone)
        try:
            button.configure(background=parent.cget("background"))
        except tk.TclError:
            button.configure(background=COLORS["bg"])
        self.controls.append((button, None))
        return button

    def _combo(self, parent, variable, values, width=20):
        combo = ttk.Combobox(parent, textvariable=variable, values=values, state="readonly", width=width)
        self.controls.append((combo, "readonly"))
        return combo

    def _entry(self, parent, variable, width=20, show=None):
        entry = ttk.Entry(parent, textvariable=variable, width=width, show=show or "")
        self.controls.append((entry, "normal"))
        return entry

    def _check(self, parent, text, variable, command):
        widget = ttk.Checkbutton(parent, text=text, variable=variable, command=command)
        self.controls.append((widget, "normal"))
        return widget

    def _editor(self, parent, title, readonly=False, height=4):
        editor = CodeEditor(parent, title, readonly=readonly, height=height)
        self.editors.append(editor)
        if hasattr(editor, "set_hint"):
            editor.set_hint("Your result will appear here." if readonly else "Type or paste your text here…")
        return editor

    def _tree(self, parent, columns, height=5):
        frame = ttk.Frame(parent)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=[item[0] for item in columns], show="headings", height=height)
        for key, label, width in columns:
            tree.heading(key, text=label)
            tree.column(key, width=width, minwidth=60, stretch=True)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        return frame, tree

    def _page(self, tab_title, title, subtitle):
        tab = ScrollableTab(self.tabs)
        self.tabs.add(tab, text=f"  {tab_title}  ")
        frame = tab.body
        frame.columnconfigure(0, weight=1)
        heading = ttk.Frame(frame)
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        tones = {"Encode & decode": "blue", "Obfuscation": "purple",
                 "Compare": "teal", "Saved work": "amber"}
        color = BUTTON_TONES[tones.get(title, "blue")]["text"]
        ttk.Label(heading, text=title, foreground=color,
                  font=(theme.HEADING_FAMILY, 13)).pack(side="left")
        ttk.Label(heading, text=subtitle, style="Muted.TLabel").pack(side="left", padx=16)
        return tab, frame

    def _scroll_active_tab(self, event):
        selected = self.tabs.select()
        if selected:
            return self.tabs.nametowidget(selected).scroll_wheel(event)

    def _build(self):
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)
        header = tk.Frame(self.root, bg=COLORS["bg"], padx=20, pady=8)
        header.grid(row=0, column=0, sticky="ew")
        logo = tk.Canvas(header, width=34, height=34, bg=COLORS["bg"], highlightthickness=0)
        logo.pack(side="left", padx=(0, 10))
        for x, y, color in [(1, 1, BUTTON_TONES["blue"]["color"]),
                            (19, 1, BUTTON_TONES["purple"]["color"]),
                            (1, 19, BUTTON_TONES["teal"]["color"]),
                            (19, 19, BUTTON_TONES["amber"]["color"])]:
            logo.create_oval(x, y, x + 13, y + 13, fill=color, outline=color)
        brand = tk.Frame(header, bg=COLORS["bg"])
        brand.pack(side="left")
        tk.Label(brand, text="PayloadLab", bg=COLORS["bg"], fg=COLORS["text"],
                 font=(theme.HEADING_FAMILY, 18)).pack(anchor="w")
        tk.Label(brand, text="Encoding made simple", bg=COLORS["bg"],
                 fg=COLORS["muted"], font=(theme.FONT_FAMILY, 10)).pack(anchor="w")
        self._button(header, "Save screenshot", self.save_screenshot, 160, tone="teal").pack(side="right")
        if self.display_name:
            self.greeting_label = tk.Label(header, text=f"Welcome, {self.display_name}",
                bg=COLORS["bg"], fg=BUTTON_TONES["blue"]["text"], font=theme.BUTTON_FONT,
                wraplength=340, justify="right")
            self.greeting_label.pack(side="right", padx=(10, 18))
        self.tabs = ttk.Notebook(self.root)
        self.tabs.grid(row=1, column=0, sticky="nsew", padx=14)
        self._build_encoding()
        self._build_obfuscation()
        self._build_testing()
        self._build_reports()
        self._build_project_tools()
        self.status = StatusPanel(self.root)
        self.status.grid(row=3, column=0, sticky="ew", padx=16, pady=(6, 8))
        self.progress = ttk.Progressbar(self.root, mode="indeterminate")
        self.progress.grid(row=2, column=0, sticky="ew", padx=16, pady=(4, 0))
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.bind(sequence, self._scroll_active_tab, add="+")
        self._encoding_key_state()
        self._obf_key_state()
        self.status.show("Ready", "Write some text above to get started.")

    def _editor_tools(self, editor, output=False):
        if output:
            self._button(editor.toolbar, "Copy", lambda: self.copy_editor(editor),
                         width=70, tone="teal").pack(side="left", padx=3)
            self._button(editor.toolbar, "Save text", lambda: self.save_editor(editor),
                         width=94, tone="blue").pack(side="left", padx=3)
        else:
            self._button(editor.toolbar, "Open file", lambda: self.open_input(editor),
                         width=94, tone="blue").pack(side="left", padx=3)

    def _build_encoding(self):
        self.encoding_page, page = self._page("Encode / Decode", "Encode & decode",
                                             "Write your text, then choose Encode or Decode.")
        controls = ttk.Frame(page)
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(controls, text="Method").pack(side="left", padx=(0, 8))
        method = self._combo(controls, self.enc_method, ["Base64", "XOR (hex)", "ROT13"], 18)
        method.pack(side="left")
        method.bind("<<ComboboxSelected>>", lambda event: self._encoding_key_state())
        self.enc_key_frame = ttk.Frame(controls)
        ttk.Label(self.enc_key_frame, text="Key").pack(side="left", padx=(18, 8))
        self.enc_key_entry = self._entry(self.enc_key_frame, self.enc_key, 20, show="•")
        self.enc_key_entry.pack(side="left")
        self.enc_show = self._check(self.enc_key_frame, "Show", self.enc_show_key, self._encoding_key_state)
        self.enc_show.pack(side="left", padx=5)
        self.enc_options = ttk.Frame(page, padding=(8, 5))
        self.enc_options.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.enc_more_button = self._button(controls, "More options",
            lambda: self._toggle_options(self.enc_options, self.enc_more_button), 128)
        self.enc_more_button.pack(side="right")
        self._button(self.enc_options, "Try an example", lambda: self.encoding_input.set_value("Diya"),
                     130, tone="purple").pack(side="left", padx=3)
        self._button(self.enc_options, "Clear input", lambda: self.encoding_input.clear(),
                     104).pack(side="left", padx=3)
        self._button(self.enc_options, "Clear result", lambda: self.encoding_output.clear(),
                     110).pack(side="left", padx=3)
        self.enc_options.grid_remove()
        page.rowconfigure(3, weight=1)
        area = ttk.Panedwindow(page, orient="vertical")
        area.grid(row=3, column=0, sticky="nsew")
        top = ttk.Frame(area)
        top.columnconfigure(0, weight=1)
        top.rowconfigure(0, weight=1)
        self.encoding_input = self._editor(top, "Your text", height=4)
        self.encoding_input.grid(row=0, column=0, sticky="nsew")
        self._editor_tools(self.encoding_input)
        actions = ttk.Frame(top)
        actions.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        self.encode_button = self._button(actions, "Encode", self.encode, 136, True, tone="blue")
        self.encode_button.pack(side="left", padx=(0, 8))
        self.decode_button = self._button(actions, "Decode", self.decode, 136, True, tone="teal")
        self.decode_button.pack(side="left")
        self.use_result_button = self._button(actions, "Use result as input",
            self.use_encoding_result, 205, tone="teal")
        self.use_result_button.pack(side="left", padx=(8, 0))
        ttk.Label(actions, text="Decode reads the encoded text in Your text above.",
                  style="Muted.TLabel", wraplength=430).pack(side="left", padx=14)
        bottom = ttk.Frame(area)
        bottom.columnconfigure(0, weight=1)
        bottom.rowconfigure(0, weight=1)
        self.encoding_output = self._editor(bottom, "Result", readonly=True, height=4)
        self.encoding_output.grid(row=0, column=0, sticky="nsew")
        self._editor_tools(self.encoding_output, output=True)
        area.add(top, weight=1)
        area.add(bottom, weight=1)

    def _build_obfuscation(self):
        self.obfuscation_page, page = self._page("Obfuscation", "Obfuscation", "Choose how you want to change the text.")
        controls = ttk.Frame(page)
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 7))
        ttk.Label(controls, text="Method").pack(side="left", padx=(0, 7))
        method = self._combo(controls, self.obf_method, list(self.METHOD_LABELS.values()), 21)
        method.pack(side="left")
        method.bind("<<ComboboxSelected>>", lambda event: self._obf_key_state())
        self.obf_key_frame = ttk.Frame(controls)
        ttk.Label(self.obf_key_frame, text="XOR key").pack(side="left", padx=(14, 6))
        self.obf_key_entry = self._entry(self.obf_key_frame, self.obf_key, 16, show="•")
        self.obf_key_entry.pack(side="left")
        self._check(self.obf_key_frame, "Show", self.obf_show_key,
                    lambda: self.obf_key_entry.configure(show="" if self.obf_show_key.get() else "•")).pack(side="left", padx=3)
        self.layer_summary = tk.StringVar(value="Single method")
        ttk.Label(controls, textvariable=self.layer_summary, style="Muted.TLabel").pack(side="left", padx=14)
        self.obf_options = ttk.Frame(page, padding=(8, 5))
        self.obf_options.grid(row=2, column=0, sticky="ew", pady=(0, 7))
        self.obf_options.columnconfigure(0, weight=1)
        self.obf_more_button = self._button(controls, "More options",
            lambda: self._toggle_options(self.obf_options, self.obf_more_button), 128)
        self.obf_more_button.pack(side="right")
        layerbar = ttk.Frame(self.obf_options)
        layerbar.grid(row=0, column=0, sticky="ew")
        layerbar.columnconfigure(0, weight=1)
        self.layers_list = tk.Listbox(layerbar, height=2, bg=COLORS["input"], fg=COLORS["text"],
                                     selectbackground=COLORS["hover"], selectforeground=COLORS["accent"],
                                     highlightthickness=1, highlightbackground=COLORS["border"], borderwidth=0,
                                     activestyle="none", exportselection=False, font=theme.UI_FONT)
        self.layers_list.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        buttons = ttk.Frame(layerbar)
        buttons.grid(row=0, column=1, sticky="n")
        self._button(buttons, "Add layer", self.add_layer, 95, tone="purple").pack(side="left", padx=2)
        self._button(buttons, "↑", lambda: self.move_layer(-1), 34).pack(side="left", padx=2)
        self._button(buttons, "↓", lambda: self.move_layer(1), 34).pack(side="left", padx=2)
        self._button(buttons, "Remove", self.remove_layer, 80).pack(side="left", padx=2)
        self._button(buttons, "Clear layers", self.clear_layers, 100).pack(side="left", padx=2)
        settings = ttk.Frame(self.obf_options)
        settings.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        ttk.Label(settings, text="Characters per group").pack(side="left", padx=(0, 6))
        self._spin(settings, self.chunk_size, 1000).pack(side="left")
        ttk.Label(settings, text="Extra characters per letter").pack(side="left", padx=(18, 6))
        self._spin(settings, self.noise_count, 10).pack(side="left")
        self._button(settings, "Restore pasted output", self.decode_obfuscation,
                     174, tone="teal").pack(side="right", padx=3)
        self._button(settings, "Use result as input",
                     lambda: self.obfuscation_input.set_value(self.obfuscation_output.get_value()),
                     160).pack(side="right", padx=3)
        self.obf_options.grid_remove()
        page.rowconfigure(3, weight=1)
        area = ttk.Panedwindow(page, orient="vertical")
        area.grid(row=3, column=0, sticky="nsew")
        top = ttk.Frame(area)
        top.columnconfigure(0, weight=1)
        top.rowconfigure(0, weight=1)
        self.obfuscation_input = self._editor(top, "Your text", height=3)
        self.obfuscation_input.grid(row=0, column=0, sticky="nsew")
        self._editor_tools(self.obfuscation_input)
        actions = ttk.Frame(top)
        actions.grid(row=1, column=0, sticky="ew", pady=7)
        self._button(actions, "Apply", self.apply_obfuscation, 136, True, tone="purple").pack(side="left", padx=(0, 8))
        self._button(actions, "Undo last result", self.restore_obfuscation_bundle,
                     156, tone="teal").pack(side="left")
        bottom = ttk.Frame(area)
        bottom.columnconfigure(0, weight=1)
        bottom.rowconfigure(0, weight=1)
        self.obfuscation_output = self._editor(bottom, "Result", readonly=True, height=3)
        self.obfuscation_output.grid(row=0, column=0, sticky="nsew")
        self._editor_tools(self.obfuscation_output, output=True)
        area.add(top, weight=1)
        area.add(bottom, weight=1)

    def _spin(self, parent, variable, maximum):
        spin = tk.Spinbox(parent, from_=1, to=maximum, textvariable=variable, width=4,
                          bg=COLORS["input"], fg=COLORS["text"], insertbackground=COLORS["accent"],
                          buttonbackground=COLORS["panel"], relief="flat",
                          highlightthickness=1, highlightbackground=COLORS["border"], font=theme.UI_FONT)
        self.controls.append((spin, "normal"))
        return spin

    def _build_testing(self):
        self.testing_page, page = self._page("Compare", "Compare", "Try the example or compare your own text.")
        controls = ttk.Frame(page)
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 7))
        self._button(controls, "Compare my text", self.compare, 155, True, tone="teal").pack(side="left", padx=(0, 7))
        self._button(controls, "Try sample demo", self.run_sample, 150, tone="amber").pack(side="left")
        self.test_options = ttk.Frame(page, padding=(8, 5))
        self.test_options.grid(row=2, column=0, sticky="ew", pady=(0, 7))
        self.test_more_button = self._button(controls, "More options",
            lambda: self._toggle_options(self.test_options, self.test_more_button), 128)
        self.test_more_button.pack(side="right")
        settings = ttk.Frame(self.test_options)
        settings.grid(row=0, column=0, sticky="ew")
        ttk.Label(settings, text="Comparison key").pack(side="left", padx=(0, 6))
        self._entry(settings, self.test_key, 16, show="•").pack(side="left")
        ttk.Label(settings, text="Words to look for").pack(side="left", padx=(15, 6))
        keyword_combo = self._combo(settings, self.keyword_mode,
                                   ["Sample defaults", "Custom (one per line)", "None"], 23)
        keyword_combo.pack(side="left")
        keyword_combo.bind("<<ComboboxSelected>>", lambda event: self._keyword_controls())
        self._button(settings, "Check toolkit", self.run_self_test, 122,
                     tone="purple").pack(side="left", padx=12)
        self.custom_keywords_frame = ttk.Frame(self.test_options)
        self.custom_keywords_frame.grid(row=1, column=0, sticky="ew", pady=(5, 0))
        self.custom_keywords_frame.columnconfigure(1, weight=1)
        ttk.Label(self.custom_keywords_frame, text="One word or phrase\nper line", style="Muted.TLabel").grid(
            row=0, column=0, padx=(0, 10))
        self.custom_keywords = tk.Text(self.custom_keywords_frame, height=2, bg=COLORS["input"], fg=COLORS["text"],
                                       insertbackground=COLORS["accent"], font=theme.CODE_FONT, borderwidth=0,
                                       highlightthickness=1, highlightbackground=COLORS["border"])
        self.custom_keywords.grid(row=0, column=1, sticky="ew")
        self.custom_keywords_frame.grid_remove()
        self.test_options.grid_remove()
        page.rowconfigure(3, weight=1)
        area = ttk.Panedwindow(page, orient="vertical")
        area.grid(row=3, column=0, sticky="nsew")
        self.testing_input = self._editor(area, "Your test text", height=3)
        self._editor_tools(self.testing_input)
        results = ttk.Frame(area)
        results.columnconfigure(0, weight=1)
        results.rowconfigure(0, weight=1)
        results.rowconfigure(1, weight=1)
        frame, self.testing_tree = self._tree(results, [
            ("method", "Method", 400), ("matches", "Words found", 260),
            ("restore", "Original restored?", 140), ("chars", "Size", 100),
        ], height=3)
        frame.grid(row=0, column=0, sticky="nsew", pady=(0, 5))
        self.testing_tree.bind("<<TreeviewSelect>>", self._testing_selected)
        self.testing_output = self._editor(results, "Selected result", readonly=True, height=2)
        self.testing_output.grid(row=1, column=0, sticky="nsew")
        self._editor_tools(self.testing_output, output=True)
        area.add(self.testing_input, weight=1)
        area.add(results, weight=2)
        ttk.Label(page, text="Simulated word checks only. Your text is never run as code.",
                  style="Muted.TLabel", font=(theme.FONT_FAMILY, 10)).grid(row=4, column=0, sticky="w", pady=(5, 0))

    def _build_reports(self):
        self.reports_page, page = self._page("Saved work", "Saved work", "View results, save reports, or open earlier work.")
        actions = ttk.Frame(page)
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 7))
        ttk.Label(actions, text="Save as").pack(side="left", padx=(0, 7))
        self._combo(actions, self.export_kind, list(self.EXPORTS), 25).pack(side="left")
        self._button(actions, "Save result", self.export_selected, 112, True).pack(side="left", padx=7)
        self.report_options = ttk.Frame(page, padding=(8, 5))
        self.report_options.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.report_more_button = self._button(actions, "More options",
            lambda: self._toggle_options(self.report_options, self.report_more_button), 128)
        self.report_more_button.pack(side="right")
        self._button(self.report_options, "Refresh saved files", self.refresh_catalog, 150,
                     tone="teal").pack(side="left", padx=3)
        self._button(self.report_options, "Open saved files folder", self.open_reports_folder, 180).pack(side="left", padx=3)
        self._button(self.report_options, "Find last export", self.open_latest_export, 140).pack(side="left", padx=3)
        self.report_options.grid_remove()
        self.report_meta = ttk.Label(page, text="No experiment loaded.", style="Muted.TLabel")
        self.report_meta.grid(row=3, column=0, sticky="w", pady=(0, 6))
        page.rowconfigure(4, weight=1)
        split = ttk.Panedwindow(page, orient="vertical")
        split.grid(row=4, column=0, sticky="nsew")
        self.report_views = ttk.Notebook(split)
        current = ttk.Frame(self.report_views, padding=4)
        current.rowconfigure(0, weight=1)
        current.columnconfigure(0, weight=1)
        frame, self.variants_tree = self._tree(current, [
            ("method", "Method / layers", 390), ("chars", "Characters", 100),
            ("matches", "Literal matches", 260), ("restore", "Recorded restoration", 150),
        ], height=4)
        frame.grid(row=0, column=0, sticky="nsew")
        self.variants_tree.bind("<<TreeviewSelect>>", self._variant_selected)
        self.report_views.add(current, text="Results")
        self.current_report_view = current
        history = ttk.Frame(self.report_views, padding=4)
        history.rowconfigure(1, weight=1)
        history.columnconfigure(0, weight=1)
        bar = ttk.Frame(history)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        self._button(bar, "Load selected", self.load_selected_history, 136).pack(side="left", padx=(0, 6))
        self._button(bar, "Open JSON report", self.open_report_file, 156).pack(side="left")
        frame, self.history_tree = self._tree(history, [("saved", "Saved experiment", 300), ("file", "File", 650)], height=4)
        frame.grid(row=1, column=0, sticky="nsew")
        self.history_tree.bind("<Double-1>", lambda event: self.guard(self.load_selected_history))
        self.report_views.add(history, text="Past experiments")
        self.history_report_view = history
        bundles = ttk.Frame(self.report_views, padding=4)
        bundles.rowconfigure(2, weight=1)
        bundles.columnconfigure(0, weight=1)
        bar = ttk.Frame(bundles)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        self._button(bar, "Browse bundle", self.choose_bundle_file, 140).pack(side="left", padx=(0, 8))
        ttk.Label(bar, text="XOR key").pack(side="left", padx=(0, 6))
        self.bundle_key_entry = self._entry(bar, self.bundle_key, 21, show="•")
        self.bundle_key_entry.pack(side="left")
        self._check(bar, "Show", self.bundle_show_key,
                    lambda: self.bundle_key_entry.configure(show="" if self.bundle_show_key.get() else "•")).pack(side="left", padx=4)
        self._button(bar, "Restore selected", self.restore_selected_bundle, 155, True).pack(side="left", padx=8)
        ttk.Label(bundles, textvariable=self.bundle_path, style="Muted.TLabel").grid(row=1, column=0, sticky="ew", pady=(0, 4))
        frame, self.bundles_tree = self._tree(bundles, [
            ("file", "Saved bundle", 440), ("methods", "Layers", 420), ("key", "XOR key needed", 140),
        ], height=3)
        frame.grid(row=2, column=0, sticky="nsew")
        self.bundles_tree.bind("<<TreeviewSelect>>", self._bundle_selected)
        self.report_views.add(bundles, text="Saved bundles")
        self.bundles_report_view = bundles
        self.report_preview = self._editor(split, "Selected result", readonly=True, height=3)
        self._editor_tools(self.report_preview, output=True)
        self._button(self.report_options, "Use result in encoder",
                     lambda: self._use_preview(self.encoding_input, self.encoding_page), 168,
                     tone="teal").pack(side="left", padx=3)
        split.add(self.report_views, weight=2)
        split.add(self.report_preview, weight=1)

    def guard(self, callback):
        try:
            return callback()
        except Exception as error:
            self.status.show("Action could not be completed", str(error), kind="error")
            return None

    def _method_key(self, label):
        for method, title in self.METHOD_LABELS.items():
            if title == label:
                return method
        raise ValueError("Choose a method from the list.")

    def _settings(self, methods=None):
        used = set(lab.METHODS) if methods is None else set(methods)
        try:
            chunk = lab.positive_integer(int(self.chunk_size.get()), "Group size", 1000) if "split" in used else 3
            noise = lab.positive_integer(int(self.noise_count.get()), "Extra characters", 10) if "insert" in used else 1
            return chunk, noise
        except ValueError as error:
            self.obf_options.grid()
            self.obf_more_button.set_text("Less options")
            self.tabs.select(self.obfuscation_page)
            raise ValueError("Check More options: group size is 1–1000; extra characters are 1–10.") from error

    def _encoding_key_state(self):
        if not hasattr(self, "enc_key_entry"):
            return
        needed = self.enc_method.get() == "XOR (hex)"
        if needed:
            self.enc_key_frame.pack(side="left")
        else:
            self.enc_key_frame.pack_forget()
        enabled = not self.busy and needed
        self.enc_key_entry.configure(state="normal" if enabled else "disabled",
                                     show="" if self.enc_show_key.get() else "•")
        self.enc_show.configure(state="normal" if enabled else "disabled")

    def _keyword_controls(self):
        if self.keyword_mode.get() == "Custom (one per line)":
            self.custom_keywords_frame.grid()
        else:
            self.custom_keywords_frame.grid_remove()

    def _keywords(self):
        mode = self.keyword_mode.get()
        if mode == "Sample defaults":
            return list(lab.DEFAULT_KEYWORDS)
        if mode == "None":
            return []
        return lab.normalise_keywords(self.custom_keywords.get("1.0", "end-1c").splitlines())

    def _set_busy(self, enabled):
        self.busy = enabled
        for widget, normal_state in self.controls:
            if hasattr(widget, "set_enabled"):
                widget.set_enabled(not enabled)
            else:
                widget.configure(state="disabled" if enabled else normal_state)
        for editor in self.editors:
            editor.set_enabled(not enabled)
        self.layers_list.configure(state="disabled" if enabled else "normal")
        self.custom_keywords.configure(state="disabled" if enabled else "normal")
        self._encoding_key_state()
        self._obf_key_state()
        if enabled:
            self.progress.grid()
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.grid_remove()

    def run_job(self, title, action, on_success, lock_ui=True):
        if self.busy:
            self.status.show("A task is already running", "Wait for it to finish before starting another.", kind="warning")
            return False
        if self.closed or self.close_pending:
            return False
        if lock_ui:
            self._set_busy(True)
            self.status.show(title, "Working…")
        else:
            self.busy = True
        def worker():
            try:
                result = action()
                self.jobs.put((True, result, on_success, title))
            except Exception as error:
                self.jobs.put((False, error, on_success, title))
        self.worker = threading.Thread(target=worker, name="PayloadLab-worker", daemon=False)
        self.worker.start()
        return True

    def _poll_jobs(self):
        if self.closed:
            return
        try:
            while True:
                success, value, callback, title = self.jobs.get_nowait()
                self._set_busy(False)
                if self.close_pending:
                    self._finish_close()
                    return
                if success:
                    self.guard(lambda value=value, callback=callback: callback(value))
                else:
                    self.status.show(f"{title} failed", str(value), kind="error")
        except queue.Empty:
            pass
        if not self.closed:
            self.poll_id = self.root.after(60, self._poll_jobs)

    def _startup_loaded(self, value):
        self._populate_report()
        notice = getattr(self.model, "startup_notice", "")
        if notice:
            kind = "warning" if "could not" in notice.lower() else "info"
            self.status.show("Ready", notice, kind=kind)
        elif self.model.report is not None:
            self.status.show("Ready", "Previous experiment is available in Reports.")
        else:
            self.status.show("Ready", "Choose a method and enter text to begin.")

    def _transform_done(self, result, editor, page):
        editor.set_value(result["output"])
        self._populate_report()
        notice = result.get("notice", "")
        self.status.show(
            "Transformation complete",
            notice or "Done. Your original text was restored correctly. Copy or save the result below.",
            kind="warning" if notice else "success",
        )

    def encode(self):
        text, method, key = self.encoding_input.get_value(), self._method_key(self.enc_method.get()), self.enc_key.get()
        self.run_job("Encoding text", lambda: self.model.transform(text, [method], key),
                     lambda result: self._transform_done(result, self.encoding_output, "encoding"))

    def decode(self):
        text, method, key = self.encoding_input.get_value(), self._method_key(self.enc_method.get()), self.enc_key.get()
        self.run_job("Decoding text", lambda: self.model.decode(text, method, key),
                     lambda value: self._decoded_done(value, self.encoding_output, verified=False))

    def use_encoding_result(self):
        if not self.encoding_output.has_result:
            self.status.show("No result to copy", "Encode some text first, or paste encoded text into Your text.", kind="warning")
            return
        self.encoding_input.set_value(self.encoding_output.get_value())
        detail = "Click Decode using the same method."
        if self.enc_method.get() == "XOR (hex)":
            detail += " Keep the same XOR key."
        self.status.show("Result copied to Your text", detail)

    def _decoded_done(self, value, editor, verified):
        editor.set_value(value)
        detail = "Source checksum matched." if verified else "Text decoded. Standalone decoding does not verify the original source."
        self.status.show("Restoration complete" if verified else "Decoding complete", detail, kind="success")

    def _render_layers(self, selection=None):
        self.layers_list.delete(0, "end")
        for index, method in enumerate(self.layer_methods, 1):
            self.layers_list.insert("end", f"{index}.  {self.METHOD_LABELS[method]}")
        if selection is not None and self.layer_methods:
            self.layers_list.selection_set(selection)
            self.layers_list.see(selection)
        count = len(self.layer_methods)
        self.layer_summary.set(f"{count} layer{'s' if count != 1 else ''} active" if count else "Single method")
        self._obf_key_state()

    def add_layer(self):
        if len(self.layer_methods) >= lab.MAX_LAYERS:
            raise ValueError("A stack can contain at most 8 layers.")
        self.layer_methods.append(self._method_key(self.obf_method.get()))
        self._render_layers(len(self.layer_methods) - 1)

    def remove_layer(self):
        if not self.layer_methods:
            return
        selected = self.layers_list.curselection()
        index = selected[0] if selected else len(self.layer_methods) - 1
        self.layer_methods.pop(index)
        self._render_layers(min(index, len(self.layer_methods) - 1))

    def move_layer(self, offset):
        selected = self.layers_list.curselection()
        if not selected:
            return
        index, target = selected[0], selected[0] + offset
        if 0 <= target < len(self.layer_methods):
            self.layer_methods[index], self.layer_methods[target] = self.layer_methods[target], self.layer_methods[index]
            self._render_layers(target)

    def clear_layers(self):
        self.layer_methods.clear()
        self._render_layers()

    def _obf_methods(self):
        return list(self.layer_methods) or [self._method_key(self.obf_method.get())]

    def apply_obfuscation(self):
        methods, text, key = self._obf_methods(), self.obfuscation_input.get_value(), self.obf_key.get()
        chunk, noise = self._settings(methods)
        def done(result):
            self.obf_bundle = result["report"]["results"][0]["bundle"]
            self._transform_done(result, self.obfuscation_output, "obfuscation")
        self.run_job("Applying transformations", lambda: self.model.transform(text, methods, key, chunk, noise), done)

    def decode_obfuscation(self):
        methods, text, key = self._obf_methods(), self.obfuscation_input.get_value(), self.obf_key.get()
        self.run_job("Restoring input", lambda: self.model.decode_layers(text, methods, key),
                     lambda value: self._decoded_done(value, self.obfuscation_output, verified=False))

    def restore_obfuscation_bundle(self):
        if self.obf_bundle is None:
            raise ValueError("Apply a transformation first, or load a saved bundle in Reports.")
        bundle, key = self.obf_bundle, self.obf_key.get()
        self.run_job("Restoring last bundle", lambda: self.model.restore_data(bundle, key),
                     lambda value: self._decoded_done(value, self.obfuscation_output, verified=True))

    def compare(self):
        text, key, keywords = self.testing_input.get_value(), self.test_key.get(), self._keywords()
        chunk, noise = self._settings()
        self.run_job("Comparing methods", lambda: self.model.compare(text, key, keywords, chunk, noise), self._comparison_done)

    def run_sample(self):
        self.testing_input.set_value(lab.SAMPLE_TEXT)
        self.test_key.set("lab-key")
        self.keyword_mode.set("Sample defaults")
        self._keyword_controls()
        self.compare()

    def _comparison_done(self, result):
        self.testing_mode = "comparison"
        self.testing_tree.configure(columns=("method", "matches", "restore", "chars"))
        for key, label in [("method", "Method"), ("matches", "Words found"),
                           ("restore", "Original restored?"), ("chars", "Size")]:
            self.testing_tree.heading(key, text=label)
        self.testing_tree.delete(*self.testing_tree.get_children())
        report = result["report"]
        self.testing_report = report
        for index, item in enumerate(report["results"]):
            self.testing_tree.insert("", "end", iid=f"compare:{index}", values=(
                " → ".join(item["methods"]), ", ".join(item["transformed_scan"]["matches"]) or "None",
                "Yes" if item["round_trip_ok"] else "No", item["output_characters"],
            ))
        if report["results"]:
            self.testing_tree.selection_set("compare:0")
            self.testing_output.set_value(report["results"][0]["output"])
        self._populate_report()
        summary = report["summary"]
        notice = result.get("notice", "")
        self.status.show("Comparison complete",
                         notice or f"{summary['variants_tested']} variations tested; {summary['exact_restorations']} exact restorations.",
                         kind="warning" if notice else "success")

    def run_self_test(self):
        self.run_job("Running toolkit self-tests", self.model.run_tests, self._self_test_done)

    def _self_test_done(self, result):
        self.testing_mode = "self_test"
        self.displayed_self_test = result
        self.testing_tree.delete(*self.testing_tree.get_children())
        for key, label in [("method", "Self-test"), ("matches", "Result"), ("restore", "Detail"), ("chars", "")]:
            self.testing_tree.heading(key, text=label)
        for index, item in enumerate(result["checks"]):
            self.testing_tree.insert("", "end", iid=f"check:{index}",
                                     values=(item["name"], "PASS" if item["passed"] else "FAIL", item["detail"], ""))
        self.testing_output.set_value(json.dumps(result["summary"], ensure_ascii=False, indent=2))
        summary = result["summary"]
        self.status.show("Self-test complete", f"{summary['passed']}/{summary['total']} passed; {summary['failed']} failed.",
                         kind="success" if result["all_passed"] else "error")

    def _testing_selected(self, event=None):
        selected = self.testing_tree.selection()
        if not selected:
            return
        index = int(selected[0].split(":")[1])
        if self.testing_mode == "self_test":
            if self.displayed_self_test is not None and index < len(self.displayed_self_test["checks"]):
                self.testing_output.set_value(json.dumps(self.displayed_self_test["checks"][index], ensure_ascii=False, indent=2))
        elif self.testing_report is not None and index < len(self.testing_report["results"]):
            self.testing_output.set_value(self.testing_report["results"][index]["output"])

    def _populate_report(self):
        self.variants_tree.delete(*self.variants_tree.get_children())
        report = self.model.report
        self.report_view_report = report
        if report is None:
            self.report_meta.configure(text="No experiment yet. Encoding, obfuscation and comparisons appear here.")
            return
        self.variant_index = min(self.variant_index, len(report["results"]) - 1)
        for index, item in enumerate(report["results"]):
            self.variants_tree.insert("", "end", iid=f"variant:{index}", values=(
                " → ".join(item["methods"]), item["output_characters"],
                ", ".join(item["transformed_scan"]["matches"]) or "None",
                "Yes" if item["round_trip_ok"] else "No",
            ))
        self.variants_tree.selection_set(f"variant:{self.variant_index}")
        self.report_preview.set_value(report["results"][self.variant_index]["output"])
        self.report_meta.configure(text=f"{len(report['results'])} result(s)   •   {report['original_characters']} source characters   •   Restoration status is recorded")

    def _variant_selected(self, event=None):
        selected = self.variants_tree.selection()
        if not selected or self.report_view_report is None:
            return
        index = int(selected[0].split(":")[1])
        if not 0 <= index < len(self.report_view_report["results"]):
            return
        self.variant_index = index
        self.report_preview.set_value(self.report_view_report["results"][index]["output"])

    def _catalog(self):
        return {"history": self.model.histories(), "bundles": self.model.bundles()}

    def refresh_catalog(self):
        self._populate_report()
        self.run_job("Refreshing saved files", self._catalog, self._catalog_done)

    def _catalog_done(self, result):
        self.history_tree.delete(*self.history_tree.get_children())
        self.bundles_tree.delete(*self.bundles_tree.get_children())
        self.history_rows, self.bundle_rows = {}, {}
        for index, entry in enumerate(result["history"]):
            row = f"history:{index}"
            self.history_rows[row] = entry["path"]
            self.history_tree.insert("", "end", iid=row, values=(entry["label"], Path(entry["path"]).name))
        for index, entry in enumerate(result["bundles"]):
            row = f"bundle:{index}"
            self.bundle_rows[row] = entry["path"]
            self.bundles_tree.insert("", "end", iid=row, values=(
                Path(entry["path"]).name, " → ".join(entry["methods"]), "Yes" if entry["xor_key_required"] else "No",
            ))
        self.status.show("Saved files refreshed", f"{len(result['history'])} experiment(s), {len(result['bundles'])} bundle(s).")

    def load_selected_history(self):
        selected = self.history_tree.selection()
        if not selected:
            raise ValueError("Select an experiment from the history list.")
        path = self.history_rows[selected[0]]
        self.run_job("Loading experiment", lambda: self.model.load_report(path), self._history_loaded)

    def open_report_file(self):
        path = filedialog.askopenfilename(parent=self.root, title="Open experiment report",
                                          initialdir=self._initial_directory(), filetypes=[("JSON report", "*.json"), ("All files", "*.*")])
        if path:
            self.run_job("Loading experiment", lambda: self.model.load_report(path), self._history_loaded)

    def _history_loaded(self, report):
        self._populate_report()
        self.report_views.select(self.current_report_view)
        self.status.show("Experiment loaded", "The saved report is ready. Restoration values are recorded results.", kind="success")

    def _bundle_selected(self, event=None):
        selected = self.bundles_tree.selection()
        if selected:
            self.bundle_path.set(str(self.bundle_rows[selected[0]]))

    def choose_bundle_file(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a saved bundle",
                                          initialdir=self._initial_directory(), filetypes=[("JSON bundle", "*.json"), ("All files", "*.*")])
        if path:
            self.bundle_path.set(path)
            self.status.show("Bundle selected", "Enter its XOR key if needed, then click Restore selected.")

    def restore_selected_bundle(self):
        path, key = self.bundle_path.get(), self.bundle_key.get()
        if not path:
            raise ValueError("Select a bundle from the list, or click Browse bundle.")
        self.run_job("Restoring saved bundle", lambda: self.model.restore(path, key),
                     lambda value: self._decoded_done(value, self.report_preview, verified=True))

    def export_selected(self):
        label = self.export_kind.get()
        if label not in self.EXPORTS:
            raise ValueError("Choose an export format.")
        kind, extension = self.EXPORTS[label]
        path = filedialog.asksaveasfilename(
            parent=self.root, title=f"Save {label}", initialdir=self._initial_directory(),
            initialfile=f"payloadlab_{kind}{extension}", defaultextension=extension,
            filetypes=[(label, f"*{extension}"), ("All files", "*.*")], confirmoverwrite=False,
        )
        if not path:
            return
        variant = self.variant_index
        self.run_job("Saving export", lambda: self.model.export(kind, path, variant), self._export_done)

    def _export_done(self, path):
        self.latest_export = Path(path)
        self.status.show("File saved", str(path), kind="success")

    def save_editor(self, editor):
        text = editor.get_value()
        path = filedialog.asksaveasfilename(parent=self.root, title="Save exact text output",
                                            initialdir=self._initial_directory(), defaultextension=".txt",
                                            filetypes=[("Text file", "*.txt"), ("All files", "*.*")], confirmoverwrite=False)
        if path:
            self.run_job("Saving text", lambda: lab.write_text_output(text, path), self._export_done)

    def open_input(self, editor):
        path = filedialog.askopenfilename(parent=self.root, title="Open UTF-8 text file",
                                          initialdir=str(lab.config.PROJECT_DIR),
                                          filetypes=[("Text files", "*.txt *.py *.json *.csv"), ("All files", "*.*")])
        if not path:
            return
        def read():
            source = Path(path)
            if source.stat().st_size > lab.MAX_FILE_BYTES:
                raise ValueError("Input file is too large.")
            with source.open("r", encoding="utf-8", newline="") as handle:
                text = handle.read()
            lab.check_text(text)
            return text
        def loaded(text):
            editor.set_value(text)
            self.status.show("File loaded", f"{len(text)} characters loaded from {Path(path).name}.", kind="success")
        self.run_job("Loading text file", read, loaded)

    def copy_editor(self, editor):
        value = editor.get_value()
        if "\x00" in value:
            self.status.show("Use Save text for an exact copy",
                             "This text contains NUL characters, which the system clipboard may truncate.",
                             kind="warning")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.status.show("Copied to clipboard", f"{len(value)} characters copied.", kind="success")

    def _initial_directory(self):
        return str(lab.config.REPORTS_DIR if lab.config.REPORTS_DIR.is_dir() else lab.config.PROJECT_DIR)

    def _use_preview(self, editor, page):
        editor.set_value(self.report_preview.get_value())
        self.tabs.select(page)
        self.status.show("Output moved to input", "Choose the next action.")

    def open_reports_folder(self):
        lab.config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        self._open_local_path(lab.config.REPORTS_DIR)

    def open_latest_export(self):
        if self.latest_export is None or not self.latest_export.exists():
            raise ValueError("Save an export first.")
        self._open_local_path(self.latest_export.parent)

    def _open_local_path(self, path):
        path = Path(path).resolve()
        if not path.is_dir():
            raise ValueError("Choose a reports folder to open.")
        if os.name == "nt":
            os.startfile(str(path))
        else:
            webbrowser.open(path.as_uri())
        self.status.show("Opened", str(path))

    def _tab_changed(self, event=None):
        if hasattr(self, "reports_page"):
            selected = self.tabs.select()
            tones = {
                str(self.encoding_page): "blue", str(self.obfuscation_page): "purple",
                str(self.testing_page): "teal", str(self.reports_page): "amber",
            }
            palette = BUTTON_TONES[tones.get(selected, "blue")]
            selected_background = palette["soft"] if tones.get(selected) == "amber" else palette["color"]
            selected_foreground = palette["text"] if tones.get(selected) == "amber" else "#ffffff"
            ttk.Style(self.root).map(
                "TNotebook.Tab",
                background=[("selected", selected_background), ("active", COLORS["hover"])],
                foreground=[("selected", selected_foreground), ("active", COLORS["text"])],
            )
        if hasattr(self, "reports_page") and self.tabs.select() == str(self.reports_page) and not self.busy and not getattr(self, "demo_mode", False):
            self.refresh_catalog()

    def _keyboard_action(self, event=None):
        selected = self.tabs.select()
        if selected == str(self.encoding_page):
            self.guard(self.encode)
        elif selected == str(self.obfuscation_page):
            self.guard(self.apply_obfuscation)
        elif selected == str(self.testing_page):
            self.guard(self.compare)
        return "break"

    def request_close(self):
        if self.closed:
            return
        if self.busy:
            self.close_pending = True
            self.status.show("Closing after the current task", "Waiting for the active operation to finish.", kind="warning")
        else:
            self._finish_close()

    def _finish_close(self):
        self.closed = True
        if self.poll_id is not None:
            try:
                self.root.after_cancel(self.poll_id)
            except tk.TclError:
                pass
        self.root.destroy()


    def _toggle_options(self, panel, button):
        if panel.winfo_manager():
            panel.grid_remove()
            button.set_text("More options")
        else:
            panel.grid()
            button.set_text("Less options")


    def _obf_key_state(self):
        needed = "xor" in self.layer_methods or self.obf_method.get() == "XOR (hex)"
        if needed:
            self.obf_key_frame.pack(side="left")
        else:
            self.obf_key_frame.pack_forget()
        self.obf_key_entry.configure(state="normal" if needed and not self.busy else "disabled",
                                     show="" if self.obf_show_key.get() else "•")


    def _build_project_tools(self):
        self.tools_page, page = self._page("Project tools", "Project tools", "File tools, static analysis and project evidence.")
        page.rowconfigure(1, weight=1)
        book = ttk.Notebook(page)
        book.grid(row=1, column=0, sticky="nsew")
        self.tools_book = book
        self._build_binary_tool(book)
        self._build_behavior_tool(book)
        self._build_evidence_tool(book)
        self._build_diagram_tool(book)
        self._build_static_analysis_tool(book)
        from advanced.ui import create_advanced_tools
        self.advanced_tools = create_advanced_tools(self, book)

    def _build_binary_tool(self, book):
        page = ttk.Frame(book, padding=10)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(3, weight=1)
        book.add(page, text="Binary files")
        self.binary_page = page
        self.binary_method = tk.StringVar(value="Base64")
        self.binary_key = tk.StringVar()
        self.binary_file_label = tk.StringVar(value="Choose a file. Up to 1 MB; files are never executed.")
        controls = ttk.Frame(page)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self._button(controls, "Choose binary file", self.open_binary_file, 175, tone="blue").pack(side="left", padx=(0, 8))
        self._combo(controls, self.binary_method, ["Base64", "XOR (hex)"], 15).pack(side="left")
        ttk.Label(controls, text="XOR key").pack(side="left", padx=(14, 6))
        self._entry(controls, self.binary_key, 16, show="•").pack(side="left")
        self._button(controls, "Encode file", self.encode_binary_file, 145, True).pack(side="left", padx=8)
        ttk.Label(page, textvariable=self.binary_file_label, style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(0, 6))
        actions = ttk.Frame(page)
        actions.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self._button(actions, "Open binary bundle", self.open_binary_bundle, 180).pack(side="left", padx=(0, 5))
        self._button(actions, "Restore bytes", self.restore_binary_file, 145, tone="teal").pack(side="left", padx=3)
        self._button(actions, "Save bundle", self.save_binary_bundle, 135).pack(side="left", padx=3)
        self._button(actions, "Save encoded text", self.save_binary_encoded, 175).pack(side="left", padx=3)
        self._button(actions, "Save restored .bin", self.save_restored_binary, 175, tone="teal").pack(side="left", padx=3)
        panels = ttk.Panedwindow(page, orient="vertical")
        panels.grid(row=3, column=0, sticky="nsew")
        self.binary_preview = self._editor(panels, "Binary preview — hexadecimal", readonly=True, height=4)
        self.binary_encoded = self._editor(panels, "Encoded output — text", readonly=True, height=4)
        panels.add(self.binary_preview, weight=1)
        panels.add(self.binary_encoded, weight=1)

    def open_binary_file(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose binary input",
            filetypes=[("Binary files", "*.bin"), ("All files", "*.*")])
        if path:
            self.run_job("Reading binary file", lambda: self.model.load_binary(path), self._binary_loaded)

    def _binary_loaded(self, result):
        self.binary_file_label.set(f"{result['name']} — {result['size']:,} bytes")
        self.binary_preview.set_value(result["preview"])
        self.binary_encoded.clear()
        self.status.show("Binary file loaded", "Choose Base64 or XOR, then Encode file.", kind="success")

    def encode_binary_file(self):
        method = "xor" if self.binary_method.get() == "XOR (hex)" else "base64"
        key = self.binary_key.get()
        self.run_job("Encoding binary file", lambda: self.model.encode_binary(method, key), self._binary_encoded_done)

    def _binary_encoded_done(self, bundle):
        self.binary_encoded.set_value(bundle["output"])
        self.binary_preview.set_value(lab.binary_preview(self.model.binary_data))
        self.binary_file_label.set(f"{bundle['source_name']} — {bundle['source_bytes']:,} bytes — {bundle['method']}")
        self.status.show("Binary encoding complete", "Exact byte restoration and source SHA-256 matched.", kind="success")

    def open_binary_bundle(self):
        path = filedialog.askopenfilename(parent=self.root, title="Open binary bundle",
            initialdir=self._initial_directory(), filetypes=[("JSON bundle", "*.json"), ("All files", "*.*")])
        if path:
            self.run_job("Opening binary bundle", lambda: self.model.load_binary_bundle(path), self._binary_bundle_loaded)

    def _binary_bundle_loaded(self, bundle):
        self.binary_encoded.set_value(bundle["output"])
        self.binary_preview.set_value(f"Bundle ready: {bundle['source_bytes']:,} original bytes.\nClick Restore bytes to verify and recover them.")
        self.binary_file_label.set(f"{bundle['source_name']} — {bundle['method']} bundle")
        self.binary_method.set("XOR (hex)" if bundle["method"] == "xor" else "Base64")
        self.status.show("Binary bundle loaded", "Enter its XOR key if needed, then Restore bytes.")

    def restore_binary_file(self):
        key = self.binary_key.get()
        def done(data):
            self.binary_preview.set_value(lab.binary_preview(data))
            bundle = self.model.binary_bundle
            self.binary_file_label.set(f"Restored {bundle['source_name']} — {len(data):,} bytes")
            self.status.show("Binary restoration verified", "Length and SHA-256 match. Use Save restored .bin.", kind="success")
        self.run_job("Restoring binary bytes", lambda: self.model.restore_binary(key), done)

    def _save_tool_data(self, title, extension, writer):
        path = filedialog.asksaveasfilename(parent=self.root, title=title,
            initialdir=self._initial_directory(), defaultextension=extension,
            filetypes=[(title, f"*{extension}"), ("All files", "*.*")], confirmoverwrite=False)
        if path:
            self.run_job(title, lambda: writer(path), self._export_done)

    def save_binary_bundle(self):
        bundle = self.model.binary_bundle
        if bundle is None:
            raise ValueError("Encode a file or open a binary bundle first.")
        self._save_tool_data("Save binary bundle", ".json", lambda path: lab.write_json(bundle, path))

    def save_binary_encoded(self):
        bundle = self.model.binary_bundle
        if bundle is None:
            raise ValueError("Encode a file or open a binary bundle first.")
        output = bundle["output"]
        self._save_tool_data("Save encoded binary text", ".txt", lambda path: lab.write_text_output(output, path))

    def save_restored_binary(self):
        data = self.model.restored_binary
        if data is None:
            raise ValueError("Encode or restore a binary file first.")
        self._save_tool_data("Save restored binary bytes", ".bin", lambda path: lab.write_binary_output(data, path))

    def _build_behavior_tool(self, book):
        page = ttk.Frame(book, padding=10)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)
        book.add(page, text="Behavior demo")
        self.behavior_page = page
        options = lab.behavior_demo_options()
        self.behavior_labels = {label: name for name, label in options}
        self.behavior_demo = tk.StringVar(value=options[0][1])
        self.behavior_pipeline = tk.StringVar(value="ROT13 + Base64")
        self.behavior_key = tk.StringVar(value="lab-key")
        controls = ttk.Frame(page)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(controls, text="Built-in example").pack(side="left", padx=(0, 6))
        demo = self._combo(controls, self.behavior_demo, list(self.behavior_labels), 21)
        demo.pack(side="left")
        demo.bind("<<ComboboxSelected>>", lambda event: self._behavior_source())
        self._combo(controls, self.behavior_pipeline,
            ["Base64", "XOR", "ROT13 + Base64", "Insertion + Base64", "Current layer stack"], 22).pack(side="left", padx=8)
        ttk.Label(controls, text="Key").pack(side="left", padx=(4, 6))
        self._entry(controls, self.behavior_key, 12, show="•").pack(side="left")
        self._button(controls, "Compare behavior", self.compare_behavior, 175, True, tone="teal").pack(side="left", padx=8)
        ttk.Label(page, text="Only these fixed harmless examples run. Input files and arbitrary scripts are never executed.",
                  style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(0, 6))
        panels = ttk.Panedwindow(page, orient="vertical")
        panels.grid(row=2, column=0, sticky="nsew")
        self.behavior_source = self._editor(panels, "Approved demo source", readonly=True, height=3)
        outputs = ttk.Frame(panels)
        outputs.columnconfigure(0, weight=1)
        outputs.columnconfigure(1, weight=1)
        outputs.rowconfigure(0, weight=1)
        self.behavior_original = self._editor(outputs, "Original run", readonly=True, height=5)
        self.behavior_original.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        self.behavior_restored = self._editor(outputs, "Restored run", readonly=True, height=5)
        self.behavior_restored.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        panels.add(self.behavior_source, weight=1)
        panels.add(outputs, weight=2)
        bar = ttk.Frame(page)
        bar.grid(row=3, column=0, sticky="ew", pady=(7, 0))
        self._button(bar, "Save JSON", lambda: self.save_behavior("json"), 125).pack(side="left", padx=(0, 6))
        self._button(bar, "Save HTML", lambda: self.save_behavior("html"), 125).pack(side="left")
        self._behavior_source()

    def _behavior_source(self):
        demo_id = self.behavior_labels.get(self.behavior_demo.get())
        if demo_id:
            self.behavior_source.set_value(lab.BEHAVIOR_DEMOS[demo_id]["source"])
            self.behavior_original.clear()
            self.behavior_restored.clear()
            self.model.behavior_report = None

    def compare_behavior(self):
        demo_id = self.behavior_labels.get(self.behavior_demo.get())
        pipelines = {"Base64": ["base64"], "XOR": ["xor"], "ROT13 + Base64": ["rot13", "base64"],
                     "Insertion + Base64": ["insert", "base64"]}
        label = self.behavior_pipeline.get()
        methods = self._obf_methods() if label == "Current layer stack" else pipelines.get(label)
        if methods is None:
            raise ValueError("Choose a demo transformation.")
        key = self.behavior_key.get()
        self.run_job("Comparing fixed demo behavior",
            lambda: self.model.compare_behavior(demo_id, methods, key), self._behavior_done)

    def _behavior_done(self, report):
        def display(run):
            return f"STDOUT\n{run['stdout']}\nSTDERR\n{run['stderr'] or '(empty)'}\nExit code: {run['returncode']}\nTimed out: {run['timed_out']}"
        self.behavior_original.set_value(display(report["original_run"]))
        self.behavior_restored.set_value(display(report["restored_run"]))
        summary = report["summary"]
        passed = summary["both_succeeded"] and summary["observed_outputs_equal"]
        self.status.show("Demo outputs match" if passed else "Demo comparison finished",
            f"{report['demo_label']} | {' → '.join(report['methods'])}. Compared stdout, stderr and exit code.",
            kind="success" if passed else "warning")

    def save_behavior(self, file_format):
        report = self.model.behavior_report
        if report is None:
            raise ValueError("Run a fixed behavior demo first.")
        writer = lab.write_behavior_html if file_format == "html" else lab.write_json
        self._save_tool_data(f"Save behavior {file_format.upper()}", "." + file_format, lambda path: writer(report, path))

    def _build_evidence_tool(self, book):
        page = ttk.Frame(book, padding=12)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(3, weight=1)
        book.add(page, text="Demo evidence")
        self.evidence_page = page
        ttk.Label(page, text="Save a screenshot of any tab using Save screenshot in the app header.",
                  font=theme.BUTTON_FONT).grid(row=0, column=0, sticky="w", pady=(0, 7))
        ttk.Label(page, text="Generate demo pack opens a separate demo window, captures fixed examples and saves reports. Your current work stays here.",
                  style="Muted.TLabel", wraplength=1100).grid(row=1, column=0, sticky="w", pady=(0, 10))
        bar = ttk.Frame(page)
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self._button(bar, "Generate demo pack", self.generate_evidence, 195, True, tone="blue").pack(side="left", padx=(0, 8))
        self._button(bar, "Open evidence folder", self.open_evidence_folder, 185, tone="teal").pack(side="left")
        self.evidence_output = self._editor(page, "Evidence files", readonly=True, height=8)
        self.evidence_output.grid(row=3, column=0, sticky="nsew")
        self.evidence_directory = None

    def generate_evidence(self):
        parent = filedialog.askdirectory(parent=self.root, title="Choose parent folder for demo evidence",
                                         initialdir=self._initial_directory())
        if not parent:
            return
        def done(result):
            self.evidence_directory = Path(result["directory"])
            self.evidence_output.set_value(json.dumps(result["manifest"], ensure_ascii=False, indent=2))
            self.status.show("Demo evidence ready", str(self.evidence_directory), kind="success")
        self.run_job("Generating screenshots and reports", lambda: lab.launch_demo_evidence(parent), done)

    def open_evidence_folder(self):
        if self.evidence_directory is None:
            raise ValueError("Generate a demo pack first.")
        self._open_local_path(self.evidence_directory)

    def save_screenshot(self):
        path = filedialog.asksaveasfilename(parent=self.root, title="Save application screenshot",
            initialdir=self._initial_directory(), defaultextension=".png",
            filetypes=[("PNG screenshot", "*.png")], confirmoverwrite=False)
        if not path:
            return
        self.root.after(150, lambda: self.capture_to(path))

    def capture_to(self, path, callback=None, window_id=None, include_frame=True, restore_minimized=False):
        if self.closed:
            return
        done = callback if callback is not None else self._export_done
        try:
            capture = window_capture_job(self.root, path, window_id, include_frame, restore_minimized)
        except (ValueError, tk.TclError) as error:
            self.status.show("Screenshot unavailable", str(error), kind="error")
            return
        self.run_job("Saving screenshot", capture, done, lock_ui=False)

    def _build_diagram_tool(self, book):
        page = ttk.Frame(book, padding=10)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        book.add(page, text="Diagrams")
        self.diagram_page = page
        self.diagram_kind = tk.StringVar(value="Workflow")
        controls = ttk.Frame(page)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        choice = self._combo(controls, self.diagram_kind, ["Workflow", "Architecture"], 18)
        choice.pack(side="left")
        choice.bind("<<ComboboxSelected>>", lambda event: self.draw_project_diagram())
        self._button(controls, "Save SVG", lambda: self.save_project_diagram("svg"), 120).pack(side="left", padx=6)
        self._button(controls, "Save HTML", lambda: self.save_project_diagram("html"), 125).pack(side="left", padx=3)
        self._button(controls, "Save PNG view", lambda: self.save_project_diagram("png"), 145, tone="teal").pack(side="left", padx=3)
        frame = ttk.Frame(page)
        frame.grid(row=1, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.diagram_canvas = tk.Canvas(frame, background=COLORS["bg"], highlightthickness=0)
        self.diagram_canvas.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(frame, orient="vertical", command=self.diagram_canvas.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.diagram_canvas.xview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.diagram_canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.diagram_canvas.bind("<Configure>", lambda event: self.draw_project_diagram())

    def draw_project_diagram(self):
        kind = "architecture" if self.diagram_kind.get() == "Architecture" else "workflow"
        spec = lab.diagram_spec(kind)
        canvas = self.diagram_canvas
        available_width = max(100, canvas.winfo_width() - 20)
        available_height = max(100, canvas.winfo_height() - 20)
        scale = max(.75, min(available_width / spec["width"], available_height / spec["height"], 1.8))
        offset_x = max(10, (available_width - spec["width"] * scale) / 2)
        offset_y = 10
        canvas.delete("all")
        canvas.configure(scrollregion=(0, 0, spec["width"] * scale + offset_x + 15, spec["height"] * scale + 20))
        def point(x, y):
            return offset_x + x * scale, offset_y + y * scale
        nodes = {node["id"]: node for node in spec["nodes"]}
        canvas.create_text(*point(24, 27), text=spec["title"], anchor="w",
                           font=(theme.HEADING_FAMILY, -max(16, round(21 * scale))), fill=COLORS["text"])
        canvas.create_text(*point(24, 52), text=spec["subtitle"], anchor="w",
                           font=(theme.FONT_FAMILY, -max(10, round(12 * scale))), fill=COLORS["muted"])
        for edge in spec["edges"]:
            a, b = nodes[edge["from"]], nodes[edge["to"]]
            sx, sy = a["x"] + a["width"] / 2, a["y"] + a["height"] / 2
            tx, ty = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
            if abs(tx - sx) >= abs(ty - sy):
                direction = 1 if tx >= sx else -1
                sx += direction * a["width"] / 2
                tx -= direction * b["width"] / 2
                middle = (sx + tx) / 2
                points = [point(sx, sy), point(middle, sy), point(middle, ty), point(tx, ty)]
            else:
                direction = 1 if ty >= sy else -1
                sy += direction * a["height"] / 2
                ty -= direction * b["height"] / 2
                middle = (sy + ty) / 2
                points = [point(sx, sy), point(sx, middle), point(tx, middle), point(tx, ty)]
            canvas.create_line(*[value for pair in points for value in pair], fill="#70887a",
                               width=max(1, 1.8 * scale), arrow="last", arrowshape=(8, 10, 4))
        for node in spec["nodes"]:
            x1, y1 = point(node["x"], node["y"])
            x2, y2 = point(node["x"] + node["width"], node["y"] + node["height"])
            canvas.create_rectangle(x1, y1, x2, y2, fill=node.get("color", "#ffffff"),
                                    outline="#c7d6cb", width=1)
            labels = lab._diagram_wrap(node["label"], max(12, int((node["width"] - 32) / 7.3)))
            details = lab._diagram_wrap(node["detail"], max(15, int((node["width"] - 32) / 5.9)))
            for index, line in enumerate(labels):
                canvas.create_text(*point(node["x"] + 14, node["y"] + 25 + index * 17),
                    text=line, anchor="w", fill=COLORS["text"],
                    font=(theme.HEADING_FAMILY, -max(11, round(14 * scale))))
            start = node["y"] + 49 + (len(labels) - 1) * 17
            for index, line in enumerate(details):
                canvas.create_text(*point(node["x"] + 14, start + index * 15),
                    text=line, anchor="w", fill="#42574a",
                    font=(theme.FONT_FAMILY, -max(9, round(11.5 * scale))))

    def save_project_diagram(self, file_format):
        kind = "architecture" if self.diagram_kind.get() == "Architecture" else "workflow"
        if file_format == "png":
            path = filedialog.asksaveasfilename(parent=self.root, title="Save diagram view",
                initialdir=self._initial_directory(), defaultextension=".png", filetypes=[("PNG", "*.png")], confirmoverwrite=False)
            if path:
                self.root.after(150, lambda: self.capture_to(path))
        else:
            writer = lab.write_diagram_svg if file_format == "svg" else lab.write_diagram_html
            self._save_tool_data("Save project diagram", "." + file_format, lambda path: writer(kind, path))

    def _build_static_analysis_tool(self, book):
        page = ttk.Frame(book, padding=6)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        book.add(page, text="Static analysis")
        self.static_analysis_page = page
        self.static_book = ttk.Notebook(page)
        self.static_book.grid(row=0, column=0, sticky="nsew")
        self._build_strings_tool(self.static_book)
        self._build_yara_tool(self.static_book)

    def _build_strings_tool(self, book):
        page = ttk.Frame(book, padding=9)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(3, weight=1)
        book.add(page, text="PE / ELF strings")
        self.strings_page = page
        self.strings_path = None
        self.strings_report = None
        self.strings_rows = {}
        self.strings_minimum = tk.StringVar(value="4")
        self.strings_encoding = tk.StringVar(value="All supported")
        self.strings_target_label = tk.StringVar(value="Choose a PE or ELF file to inspect.")
        self.strings_result_label = tk.StringVar(value="No extraction yet.")

        controls = ttk.Frame(page)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self._button(controls, "Choose PE / ELF file", self.open_executable_file, 185, tone="blue").pack(side="left", padx=(0, 12))
        ttk.Label(controls, text="Minimum length").pack(side="left", padx=(0, 5))
        minimum = ttk.Spinbox(controls, textvariable=self.strings_minimum, from_=3, to=64, width=5)
        minimum.pack(side="left", padx=(0, 12))
        self.controls.append((minimum, "normal"))
        self._combo(controls, self.strings_encoding,
                    ["All supported", "ASCII", "UTF-16 LE", "UTF-16 BE"], 18).pack(side="left", padx=(0, 10))
        self._button(controls, "Extract strings", self.extract_strings, 155, True, tone="teal").pack(side="left")
        ttk.Label(page, textvariable=self.strings_target_label, style="Muted.TLabel", wraplength=1050).grid(
            row=1, column=0, sticky="w", pady=(0, 6))
        actions = ttk.Frame(page)
        actions.grid(row=2, column=0, sticky="ew", pady=(0, 7))
        for file_format, label in [("json", "Save JSON"), ("csv", "Save CSV"), ("txt", "Save TXT")]:
            self._button(actions, label, lambda kind=file_format: self.save_strings(kind), 115).pack(side="left", padx=(0, 5))
        ttk.Label(actions, textvariable=self.strings_result_label, style="Muted.TLabel", wraplength=650).pack(
            side="left", padx=(10, 0))

        panels = ttk.Panedwindow(page, orient="vertical")
        panels.grid(row=3, column=0, sticky="nsew")
        table, self.strings_tree = self._tree(panels, [
            ("offset", "File offset", 125), ("section", "Section", 130),
            ("encoding", "Encoding", 135), ("value", "Extracted text", 650),
        ], height=4)
        self.strings_tree.bind("<<TreeviewSelect>>", self._strings_selected)
        self.strings_preview = self._editor(panels, "Selected string", readonly=True, height=3)
        self.strings_preview.set_hint("Select a row above to view its extracted text.")
        panels.add(table, weight=2)
        panels.add(self.strings_preview, weight=1)
        ttk.Label(page, text="Static extraction only. Files are read as data and are never executed.",
                  style="Muted.TLabel", font=(theme.FONT_FAMILY, 10)).grid(
            row=4, column=0, sticky="w", pady=(5, 0))

    def open_executable_file(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Choose a PE or ELF file",
            filetypes=[("PE / ELF files", ("*.exe", "*.dll", "*.sys", "*.elf", "*.so", "*.o")),
                       ("All files", "*.*")],
        )
        if path:
            self.strings_path = Path(path)
            self.strings_target_label.set(f"Selected: {self.strings_path.name}")
            self.status.show("File selected", "Choose the minimum length and encodings, then Extract strings.")

    def extract_strings(self):
        if self.strings_path is None:
            raise ValueError("Choose a PE or ELF file first.")
        try:
            minimum = int(self.strings_minimum.get())
        except ValueError as error:
            raise ValueError("Minimum length must be a whole number from 3 to 64.") from error
        if not 3 <= minimum <= 64:
            raise ValueError("Minimum length must be from 3 to 64.")
        encodings = {
            "All supported": None, "ASCII": ["ascii"],
            "UTF-16 LE": ["utf-16le"], "UTF-16 BE": ["utf-16be"],
        }
        label = self.strings_encoding.get()
        if label not in encodings:
            raise ValueError("Choose one of the listed text encodings.")
        path, selected = self.strings_path, encodings[label]
        self.run_job(
            "Extracting PE / ELF strings",
            lambda: lab.inspect_executable_file(path, min_length=minimum, encodings=selected),
            self._strings_done,
        )

    @staticmethod
    def _static_offset(value):
        return f"0x{value:08X}" if type(value) is int and value >= 0 else str(value)

    def _strings_done(self, report):
        self.strings_tree.delete(*self.strings_tree.get_children())
        self.strings_rows = {}
        for index, entry in enumerate(report["strings"]):
            row_id = f"string-{index}"
            text = entry["text"].replace("\r", r"\r").replace("\n", r"\n").replace("\t", r"\t")
            if len(text) > 180:
                text = text[:180] + "…"
            self.strings_tree.insert("", "end", iid=row_id, values=(
                self._static_offset(entry["offset"]), entry.get("section") or "—", entry["encoding"], text,
            ))
            self.strings_rows[row_id] = entry
        self.strings_report = report
        self.strings_preview.clear()
        self.strings_preview.title_label.configure(text="Selected string")
        name = report.get("source_name", report.get("file_name", "file"))
        short_name = name if len(name) <= 40 else name[:37] + "…"
        count = report["total_strings"]
        limited = " · limited results" if report.get("truncated") else ""
        self.strings_result_label.set(f"Result: {short_name} · {report['file_type']} · {count:,} strings{limited}")
        if report["strings"]:
            first = "string-0"
            self.strings_tree.selection_set(first)
            self.strings_tree.focus(first)
            self._strings_selected()
        else:
            self.strings_preview.set_hint("No strings matched these settings.")
        self.status.show(
            "String extraction complete",
            f"{name} · {report['file_type']} · {report['source_bytes']:,} bytes · {count:,} extracted strings{limited}",
            kind="success",
        )

    def _strings_selected(self, event=None):
        selected = self.strings_tree.selection()
        entry = self.strings_rows.get(selected[0]) if selected else None
        if entry is not None:
            self.strings_preview.set_value(entry["text"])
            title = "Selected string — capped preview" if entry.get("truncated") else "Selected string"
            self.strings_preview.title_label.configure(text=title)

    def save_strings(self, file_format):
        report = self.strings_report
        if report is None:
            raise ValueError("Extract strings from a file first.")
        writers = {"json": lab.write_json, "csv": lab.write_strings_csv, "txt": lab.write_strings_text}
        if file_format not in writers:
            raise ValueError("Choose JSON, CSV, or TXT output.")
        writer = writers[file_format]
        self._save_tool_data(
            f"Save extracted strings as {file_format.upper()}", "." + file_format,
            lambda path: writer(report, path),
        )

    def _build_yara_tool(self, book):
        page = ttk.Frame(book, padding=9)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)
        book.add(page, text="YARA rules")
        self.yara_page = page
        self.yara_target_path = None
        self.yara_target_data = None
        self.yara_source_name = None
        self.yara_report = None
        self.yara_rows = {}
        self.yara_target_label = tk.StringVar(value="Choose a file, use Encode input, or use the sample target.")
        self.yara_engine_label = tk.StringVar(value="Engine status: not checked")
        self.yara_result_label = tk.StringVar(value="No scan yet.")

        controls = ttk.Frame(page)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        self._button(controls, "Choose target file", self.open_yara_target, 170, tone="blue").pack(side="left", padx=(0, 6))
        self._button(controls, "Use Encode input", self.use_encoding_yara_target, 175, tone="purple").pack(side="left", padx=3)
        self._button(controls, "Use sample target", self.use_sample_yara_target, 175, tone="amber").pack(side="left", padx=3)
        self._button(controls, "Check YARA engine", self.check_yara_engine, 180).pack(side="right")
        labels = ttk.Frame(page)
        labels.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(labels, textvariable=self.yara_target_label, style="Muted.TLabel", wraplength=730).pack(side="left")
        ttk.Label(labels, textvariable=self.yara_engine_label, style="Muted.TLabel", wraplength=300).pack(side="right")

        panels = ttk.Panedwindow(page, orient="horizontal")
        panels.grid(row=2, column=0, sticky="nsew")
        self.yara_panes = panels
        self._yara_layout_width = None
        self.yara_rules = self._editor(panels, "Rule source", height=8)
        self.yara_rules.set_hint("Write a rule, choose Sample rule, or open a .yar file.")
        results = ttk.Frame(panels)
        results.columnconfigure(0, weight=1)
        results.rowconfigure(0, weight=1, minsize=75)
        results.rowconfigure(1, weight=4, minsize=145)
        table, self.yara_tree = self._tree(results, [
            ("rule", "Matched rule", 380), ("instances", "Stored matches", 110),
        ], height=1)
        compact = ttk.Style(self.root)
        row_height = tkfont.Font(root=self.root, font=theme.UI_FONT).metrics("linespace")
        compact.configure("StaticYara.Treeview", rowheight=max(26, row_height + 4))
        compact.configure("StaticYara.Treeview.Heading", padding=(8, 3), font=theme.BUTTON_FONT)
        self.yara_tree.configure(style="StaticYara.Treeview")
        table.grid(row=0, column=0, sticky="nsew", pady=(0, 4))
        self.yara_tree.bind("<<TreeviewSelect>>", self._yara_selected)
        self.yara_preview = self._editor(results, "Match details", readonly=True, height=4)
        self.yara_preview.set_hint("Run a scan, then select a matched rule to see its offsets and previews.")
        self.yara_preview.grid(row=1, column=0, sticky="nsew")
        panels.add(self.yara_rules, weight=2)
        panels.add(results, weight=3)
        panels.bind("<Configure>", self._size_yara_panes, add="+")
        actions = ttk.Frame(page)
        actions.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self._button(actions, "Scan rules", self.scan_yara, 150, True, tone="teal").pack(side="left", padx=(0, 7))
        self._button(actions, "Save scan JSON", self.save_yara_report, 165).pack(side="left")
        self._button(actions, "Sample rule", self.sample_yara_rules, 110, tone="amber").pack(side="left", padx=3)
        self._button(actions, "Open .yar", self.open_yara_rules, 105, tone="blue").pack(side="left", padx=3)
        ttk.Label(actions, textvariable=self.yara_result_label, style="Muted.TLabel", wraplength=430).pack(side="left", padx=14)
        ttk.Label(page, text="Static rule matching only. Target files are never executed.",
                  style="Muted.TLabel", font=(theme.FONT_FAMILY, 10)).grid(
            row=4, column=0, sticky="w", pady=(4, 0))

    def _size_yara_panes(self, event=None):
        width = self.yara_panes.winfo_width()
        if width < 200 or width == self._yara_layout_width:
            return
        self._yara_layout_width = width
        try:
            self.yara_panes.sashpos(0, max(400, min(550, int(width * .4))))
        except tk.TclError:
            pass

    def open_yara_target(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Choose a file for static YARA matching",
            filetypes=[("All files", "*.*")],
        )
        if path:
            self.yara_target_path = Path(path)
            self.yara_target_data = None
            self.yara_source_name = self.yara_target_path.name
            self.yara_target_label.set(f"Target file: {self.yara_source_name}")
            self.status.show("YARA target selected", "Choose or write a rule, then Scan rules.")

    def use_encoding_yara_target(self):
        text = self.encoding_input.get_value()
        lab.check_text(text, lab.MAX_INPUT_CHARS)
        data = text.encode("utf-8")
        self.yara_target_path = None
        self.yara_target_data = data
        self.yara_source_name = "Encode input snapshot"
        self.yara_target_label.set(f"Encode input snapshot · {len(data):,} bytes")
        self.status.show("Encode input copied for scanning", "Later edits to Encode input will not change this snapshot.")

    def use_sample_yara_target(self):
        data = lab.SAMPLE_TEXT.encode("utf-8")
        self.yara_target_path = None
        self.yara_target_data = data
        self.yara_source_name = "Sample marker text"
        self.yara_target_label.set(f"Sample marker text · {len(data):,} bytes")
        self.status.show("Sample target ready", "Choose Sample rule, then Scan rules.")

    def sample_yara_rules(self):
        self.yara_rules.set_value(lab.SAMPLE_YARA_RULE)
        self.status.show("Sample rule loaded", "It checks for harmless lab markers.")

    def open_yara_rules(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Open YARA rule source",
            filetypes=[("YARA rule files", ("*.yar", "*.yara")), ("Text files", "*.txt"), ("All files", "*.*")],
        )
        if path:
            def done(source):
                self.yara_rules.set_value(source)
                self.status.show("YARA rules loaded", Path(path).name, kind="success")
            self.run_job("Reading YARA rules", lambda: lab.read_yara_rules(path), done)

    def check_yara_engine(self):
        def done(info):
            available = info.get("available", False)
            version = info.get("version") or "available"
            self.yara_engine_label.set(f"YARA {version}" if available else "YARA unavailable")
            self.status.show(
                "YARA engine ready" if available else "YARA engine unavailable",
                info.get("detail") or ("Ready for static rule matching." if available else "Install the optional YARA engine to scan rules."),
                kind="success" if available else "warning",
            )
        self.run_job("Checking YARA engine", lab.yara_status, done)

    def scan_yara(self):
        rules = self.yara_rules.get_value()
        if not rules.strip():
            raise ValueError("Write a YARA rule, load the sample rule, or open a .yar file first.")
        if self.yara_target_path is None and self.yara_target_data is None:
            raise ValueError("Choose a target file, use Encode input, or use the sample target first.")
        path = self.yara_target_path
        data, name = self.yara_target_data, self.yara_source_name
        if path is not None:
            action = lambda: lab.scan_yara_file(path, rules, timeout=5)
        else:
            action = lambda: lab.scan_yara_bytes(data, rules, source_name=name, timeout=5)
        self.run_job("Scanning static YARA rules", action, self._yara_scan_done)

    def _yara_scan_done(self, report):
        self.yara_tree.delete(*self.yara_tree.get_children())
        self.yara_rows = {}
        for index, match in enumerate(report["matches"]):
            row_id = f"yara-{index}"
            self.yara_tree.insert("", "end", iid=row_id, values=(
                match["rule"], len(match.get("strings", [])),
            ))
            self.yara_rows[row_id] = match
        self.yara_report = report
        self.yara_preview.clear()
        summary = report.get("summary", {})
        count = summary.get("rules_matched", len(report["matches"]))
        instances = summary.get("stored_instances", sum(len(item.get("strings", [])) for item in report["matches"]))
        truncated = summary.get("truncated", False)
        name = report.get("source_name", "Target")
        short_name = name if len(name) <= 40 else name[:37] + "…"
        self.yara_result_label.set(f"Result: {short_name} · {count:,} rules · {instances:,} stored instances" + (" · limited" if truncated else ""))
        if report["matches"]:
            first = "yara-0"
            self.yara_tree.selection_set(first)
            self.yara_tree.focus(first)
            self._yara_selected()
        else:
            self.yara_preview.set_hint("No rules matched this target.")
        version = report.get("engine_version")
        if version:
            self.yara_engine_label.set(f"YARA {version}")
        self.status.show(
            "YARA scan complete",
            f"{report.get('source_name', 'Target')} · {report['source_bytes']:,} bytes · {count:,} matched rules."
            + (" Stored match previews were limited." if truncated else ""),
            kind="success",
        )

    def _yara_selected(self, event=None):
        selected = self.yara_tree.selection()
        match = self.yara_rows.get(selected[0]) if selected else None
        if match is None:
            return
        lines = []
        instances = match.get("strings", [])
        if not instances:
            lines.append("\nThe rule matched without stored string instances.")
        for instance in instances:
            lines.extend([
                f"{instance.get('identifier', '(string)')} at {self._static_offset(instance.get('offset', 0))} · {instance.get('length', 0)} bytes",
                "Text: " + str(instance.get("preview_text", "")),
                "Hex: " + str(instance.get("preview_hex", "")),
                "",
            ])
        lines.extend([
            f"Namespace: {match.get('namespace', 'default')}",
            f"Tags: {', '.join(match.get('tags', [])) or '(none)'}",
        ])
        self.yara_preview.set_value("\n".join(lines))

    def save_yara_report(self):
        report = self.yara_report
        if report is None:
            raise ValueError("Run a YARA scan first.")
        self._save_tool_data("Save static YARA scan", ".json", lambda path: lab.write_json(report, path))


def start_desktop(root):
    """Show name entry before constructing the main GUI or loading history."""
    from welcome import WelcomeScreen
    theme.resolve_fonts(root)
    return WelcomeScreen(root, lambda name: PayloadLabApp(root, display_name=name),
        colors=COLORS, font_family=theme.FONT_FAMILY, heading_family=theme.HEADING_FAMILY,
        button_factory=RoundedButton)


def main(argv=None):
    parser = argparse.ArgumentParser(description="PayloadLab desktop interface")
    parser.add_argument("--capture-demo", metavar="FOLDER", help="Generate a fixed demo evidence pack")
    parser.add_argument("--capture-screen", choices=lab.EVIDENCE_SCREENS, help=argparse.SUPPRESS)
    parser.add_argument("--evidence-folder", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.capture_demo:
        result = lab.launch_demo_evidence(args.capture_demo)
        print(str(result["directory"]))
        return 0
    if args.capture_screen:
        if not args.evidence_folder:
            parser.error("An evidence folder is required.")
        folder = Path(args.evidence_folder).expanduser().resolve()
        if not folder.is_dir():
            parser.error("The evidence folder does not exist.")
        lab.config.REPORTS_DIR = folder
        lab.config.HISTORY_DIR = folder / "history"
    enable_native_dpi()
    root = tk.Tk()
    if args.capture_screen:
        app = PayloadLabApp(root)
        EvidenceScreen(app, folder, args.capture_screen)
    else:
        start_desktop(root)
    root.mainloop()
    return 1 if args.capture_screen else 0


if __name__ == "__main__":
    raise SystemExit(main())

