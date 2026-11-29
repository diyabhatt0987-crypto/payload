"""Reusable desktop widgets; visual choices come from the shared theme."""

import tkinter as tk
from tkinter import ttk, font as tkfont

from . import theme
from .theme import COLORS, BUTTON_TONES


class ScrollableTab(ttk.Frame):
    """Keep tab controls at their requested height on short desktops."""

    def __init__(self, master):
        super().__init__(master)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, width=1, height=1, highlightthickness=0,
                                background=COLORS["bg"])
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self._show_scrollbar)

        self.container = ttk.Frame(self.canvas)
        self.container.columnconfigure(0, weight=1)
        self.window = self.canvas.create_window(0, 0, window=self.container, anchor="nw")
        self.body = ttk.Frame(self.container, padding=(14, 10, 14, 8))
        self.body.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", self._resize)
        self.container.bind("<Configure>", self._update_region)

    def _resize(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)
        self.container.rowconfigure(0, minsize=event.height)

    def _update_region(self, event):
        self.canvas.configure(scrollregion=(0, 0, event.width, event.height))

    def _show_scrollbar(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()

    def scroll_wheel(self, event):
        widget = event.widget
        while isinstance(widget, tk.Misc) and widget is not self:
            # Text areas and lists keep their own wheel when their content overflows.
            if isinstance(widget, (tk.Text, tk.Listbox, ttk.Treeview, tk.Canvas)) and widget is not self.canvas:
                if widget.yview() != (0.0, 1.0) and widget.cget("yscrollcommand"):
                    return
            if isinstance(widget, (ttk.Combobox, tk.Spinbox)):
                return
            widget = widget.master
        if widget is self and self.scrollbar.winfo_ismapped():
            upward = event.num == 4 or (event.num != 5 and event.delta > 0)
            self.canvas.yview_scroll(-1 if upward else 1, "units")
            return "break"


class RoundedButton(tk.Canvas):
    """A keyboard-accessible rounded button with a readable semantic color."""

    def __init__(self, master, text, command, width=130, height=32, primary=False, tone="blue"):
        button_font = tkfont.Font(root=master, font=theme.BUTTON_FONT)
        minimum_width = int(width)
        width = max(minimum_width, button_font.measure(str(text)) + 28)
        height = max(int(height), button_font.metrics("linespace") + 14)
        try:
            background = master.cget("background")
        except (tk.TclError, AttributeError):
            background = COLORS["panel"]
        super().__init__(
            master, width=width, height=height, background=background,
            highlightthickness=0, borderwidth=0, takefocus=1, cursor="hand2",
        )
        self._label = str(text)
        self._font = button_font
        self._minimum_width = minimum_width
        self._command = command
        self._primary = bool(primary)
        self._tone = tone if tone in BUTTON_TONES else "blue"
        self._enabled = True
        self._hovered = False
        self._pressed = False
        self._focused = False
        self._requested_width = width
        self._requested_height = height
        self.bind("<Configure>", self._draw)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        self.bind("<Return>", self._keyboard_invoke)
        self.bind("<KeyPress-space>", self._space_down)
        self.bind("<KeyRelease-space>", self._space_up)
        self._draw()

    def _is_enabled(self):
        return str(self.cget("state")) != "disabled"

    def _draw(self, event=None):
        if not self.winfo_exists():
            return
        width = self.winfo_width()
        height = self.winfo_height()
        width = width if width > 1 else self._requested_width
        height = height if height > 1 else self._requested_height
        enabled = self._is_enabled()
        palette = BUTTON_TONES[self._tone]
        if self._primary:
            fill = palette["deep"] if self._pressed or self._hovered else palette["color"]
            border, foreground = palette["color"], "#ffffff"
        else:
            fill = palette["hover"] if self._pressed or self._hovered else palette["soft"]
            border, foreground = palette["border"], palette["text"]
            if self._pressed or self._hovered:
                foreground = palette["deep"]
        if self._focused:
            border = palette["color"]
        if not enabled:
            fill, border = COLORS["disabled"], COLORS["border"]
            foreground = COLORS["muted"]
        pad = 2
        radius = min(8, max(2, (height - 2 * pad) // 3))
        x1, y1, x2, y2 = pad, pad, width - pad, height - pad
        points = [
            x1 + radius, y1, x2 - radius, y1, x2, y1,
            x2, y1 + radius, x2, y2 - radius, x2, y2,
            x2 - radius, y2, x1 + radius, y2, x1, y2,
            x1, y2 - radius, x1, y1 + radius, x1, y1,
        ]
        self.delete("all")
        self.create_polygon(
            points, smooth=True, splinesteps=24, fill=fill, outline=border,
            width=2 if self._focused else 1,
            disabledfill=COLORS["disabled"], disabledoutline=COLORS["border"],
        )
        self.create_text(
            width / 2, height / 2, text=self._label, fill=foreground,
            disabledfill=COLORS["muted"], font=self._font,
        )

    def _enter(self, event=None):
        self._hovered = True
        self._draw()

    def _leave(self, event=None):
        self._hovered = False
        self._pressed = False
        self._draw()

    def _press(self, event=None):
        if self._is_enabled():
            self.focus_set()
            self._pressed = True
            self._draw()

    def _release(self, event=None):
        pressed = self._pressed
        self._pressed = False
        self._draw()
        if pressed and event is not None:
            if 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
                self.invoke()

    def _focus_in(self, event=None):
        self._focused = True
        self._draw()

    def _focus_out(self, event=None):
        self._focused = False
        self._pressed = False
        self._draw()

    def _keyboard_invoke(self, event=None):
        self.invoke()
        return "break"

    def _space_down(self, event=None):
        if self._is_enabled():
            self._pressed = True
            self._draw()
        return "break"

    def _space_up(self, event=None):
        pressed = self._pressed
        self._pressed = False
        self._draw()
        if pressed:
            self.invoke()
        return "break"

    def invoke(self):
        if self._is_enabled() and callable(self._command):
            return self._command()
        return None

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        self._pressed = False
        tk.Canvas.configure(
            self, state="normal" if self._enabled else "disabled",
            takefocus=1 if self._enabled else 0,
            cursor="hand2" if self._enabled else "arrow",
        )
        self._draw()

    def set_text(self, text):
        self._label = str(text)
        width = max(self._minimum_width, self._font.measure(self._label) + 28)
        self._requested_width = width
        self.configure(width=width)
        self._draw()


class CodeEditor(tk.Frame):
    """Friendly editor with visual-only hints and exact raw-value preservation."""

    def __init__(self, master, title, readonly=False, height=6):
        super().__init__(
            master, background=COLORS["panel"], highlightthickness=1,
            highlightbackground=COLORS["border"], borderwidth=0,
        )
        self._readonly = bool(readonly)
        self._enabled = True
        self._updating = False
        self._raw_value = ""
        self._has_result = False
        self._hint_text = "Result appears here." if self._readonly else "Type or paste your text here..."
        palette = BUTTON_TONES["teal" if self._readonly else "blue"]
        self._header_color = palette["soft"]
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        # Color the full header row; pad its contents rather than its frame.
        self.header = tk.Frame(self, background=self._header_color)
        self.header.grid(row=0, column=0, sticky="ew")
        self.title_label = tk.Label(
            self.header, text=title.title(), background=self._header_color,
            foreground=palette["text"], font=theme.BUTTON_FONT,
        )
        self.title_label.pack(side="left", padx=(10, 0), pady=8)
        self.count_label = tk.Label(
            self.header, text="0 chars", background=self._header_color,
            foreground=COLORS["muted"], font=(theme.UI_FONT[0], max(8, theme.UI_FONT[1] - 1)),
        )
        self.count_label.pack(side="left", padx=(12, 5), pady=8)
        self.toolbar = tk.Frame(self.header, background=self._header_color)
        self.toolbar.pack(side="right", padx=(5, 8), pady=4)

        body = tk.Frame(self, background=COLORS["input"])
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.text = tk.Text(
            body, height=height, background=COLORS["input"],
            foreground=COLORS["text"], insertbackground=COLORS["accent"],
            selectbackground=COLORS["hover"], selectforeground=COLORS["text"],
            font=theme.CODE_FONT, wrap="word", relief="flat", borderwidth=0,
            highlightthickness=0, padx=11, pady=8,
            undo=not self._readonly, maxundo=100, autoseparators=True,
        )
        self.text.grid(row=0, column=0, sticky="nsew")
        self.scrollbar = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=self.scrollbar.set)

        # This is a separate label, never placeholder content in the Text widget.
        self.hint_label = tk.Label(
            self.text, text="", background=COLORS["input"],
            foreground=COLORS["muted"], font=theme.UI_FONT,
            anchor="nw", justify="left", borderwidth=0, padx=0, pady=0,
            takefocus=0,
        )
        self.hint_label.bind("<Button-1>", self._focus_from_hint)
        self.text.bind("<Configure>", self._resize_hint, add="+")
        self.text.bind("<<Modified>>", self._modified, add="+")
        self.text.edit_modified(False)
        if self._readonly:
            self.text.configure(state="disabled")
        self._refresh_hint()

    def _update_count(self):
        self.count_label.configure(text=f"{len(self._raw_value):,} chars")
        self._refresh_hint()

    def _refresh_hint(self):
        if self._raw_value:
            self.hint_label.place_forget()
            return
        message = (
            "Empty result (0 characters)"
            if self._readonly and self._has_result else self._hint_text
        )
        self.hint_label.configure(
            text=message, wraplength=max(120, self.text.winfo_width() - 28),
        )
        self.hint_label.place(x=12, y=10, relwidth=1.0, width=-28)
        self.hint_label.lift()

    def _resize_hint(self, event):
        self.hint_label.configure(wraplength=max(120, event.width - 28))

    def _focus_from_hint(self, event=None):
        if self._enabled:
            self.text.focus_set()
            if not self._readonly:
                self.text.mark_set("insert", "1.0")
        return "break"

    def _capture_edit(self):
        if self._updating or not self.text.edit_modified():
            return
        self._raw_value = self.text.get("1.0", "end-1c")
        self._has_result = self._readonly
        self.text.edit_modified(False)
        self._update_count()

    def _modified(self, event=None):
        self._capture_edit()

    def get_value(self):
        self._capture_edit()
        return self._raw_value

    @property
    def has_result(self):
        """Distinguish a computed empty result from a cleared output box."""
        return self._has_result

    def _set_value(self, value, has_result):
        if not isinstance(value, str):
            raise ValueError("Editor content must be text.")
        value.encode("utf-8")
        self._updating = True
        previous_state = str(self.text.cget("state"))
        try:
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            # Preview normal line breaks while preserving exact loaded data.
            self.text.insert("1.0", value.replace("\r\n", "\n"))
            self.text.edit_reset()
            self.text.edit_modified(False)
            self._raw_value = value
            self._has_result = bool(has_result)
        finally:
            self.text.configure(state=previous_state)
            self._updating = False
        self._update_count()

    def set_value(self, value):
        self._set_value(value, has_result=self._readonly)

    def set_hint(self, text):
        """Set a visual-only empty-state hint without touching editor data."""
        if not isinstance(text, str):
            raise ValueError("Editor hint must be text.")
        text.encode("utf-8")
        self._hint_text = text
        self._refresh_hint()

    def clear(self):
        self._set_value("", has_result=False)

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        editable = self._enabled and not self._readonly
        self.text.configure(state="normal" if editable else "disabled")
        self._refresh_hint()


class StatusPanel(tk.Frame):
    """Inline status and errors, with no modal message boxes."""

    def __init__(self, master):
        super().__init__(
            master, background=COLORS["panel"], highlightthickness=1,
            highlightbackground=COLORS["border"], borderwidth=0,
        )
        self.columnconfigure(1, weight=1)
        self.indicator = tk.Canvas(
            self, width=16, height=16, background=COLORS["panel"],
            highlightthickness=0, borderwidth=0,
        )
        self.indicator.grid(row=0, column=0, rowspan=2, padx=(12, 9), pady=10, sticky="n")
        self.message_label = tk.Label(
            self, text="", background=COLORS["panel"], foreground=COLORS["text"],
            font=theme.BUTTON_FONT, anchor="w", justify="left",
        )
        self.message_label.grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=(7, 0))
        self.detail_label = tk.Label(
            self, text="", background=COLORS["panel"], foreground=COLORS["muted"],
            font=(theme.UI_FONT[0], max(8, theme.UI_FONT[1] - 1)), anchor="w", justify="left",
        )
        self.detail_label.grid(row=1, column=1, sticky="ew", padx=(0, 12), pady=(1, 7))
        self.bind("<Configure>", self._resize)
        self.kind = "info"
        self.show("Ready", "Choose a tab to begin.")

    def _resize(self, event):
        width = max(200, event.width - 60)
        self.message_label.configure(wraplength=width)
        self.detail_label.configure(wraplength=width)

    def show(self, message, detail="", kind="info"):
        self.kind = kind
        colors = {
            "info": COLORS["accent"], "busy": COLORS["accent"],
            "success": COLORS["success"], "error": COLORS["error"],
            "warning": COLORS["warning"],
        }
        color = colors.get(kind, COLORS["accent"])
        tones = {"success": "teal", "error": "rose", "warning": "amber"}
        palette = BUTTON_TONES[tones.get(kind, "blue")]
        surface = palette["soft"]
        self.configure(background=surface, highlightbackground=palette["border"])
        self.indicator.configure(background=surface)
        self.message_label.configure(background=surface)
        self.detail_label.configure(background=surface)
        message = str(message).encode("utf-8", errors="backslashreplace").decode("utf-8")
        detail = str(detail).encode("utf-8", errors="backslashreplace").decode("utf-8")
        self.indicator.delete("all")
        self.indicator.create_oval(3, 3, 13, 13, fill=color, outline=color)
        self.message_label.configure(text=message, foreground=color)
        self.detail_label.configure(text=detail)
