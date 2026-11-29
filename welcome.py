"""Simple, session-only name entry before the PayloadLab desktop opens."""

import tkinter as tk


def clean_display_name(value):
    """Accept a short Unicode name/nickname without control characters."""
    if not isinstance(value, str):
        raise ValueError("Please enter your name.")
    name = value.strip()
    if not name or not any(char.isprintable() and not char.isspace() for char in name):
        raise ValueError("Please enter your name.")
    if len(name) > 40:
        raise ValueError("Please keep your name within 40 characters.")
    if any(not char.isprintable() and char not in "\u200c\u200d" for char in name):
        raise ValueError("Please enter your name on a single line.")
    return name


class WelcomeScreen:
    """A name-and-Continue screen, with no accounts or saved personal data."""

    def __init__(self, root, on_continue, *, colors, font_family="Segoe UI",
                 heading_family="Segoe UI Semibold", button_factory=None):
        self.root, self.on_continue = root, on_continue
        self.submitted = self.closed = False
        self.application = None
        self.focus_id = None
        self.name = tk.StringVar(master=root)
        self.error = tk.StringVar(master=root)
        root.title("PayloadLab — Welcome")
        root.configure(background=colors["bg"])
        width = min(660, root.winfo_screenwidth() - 48)
        height = min(560, root.winfo_screenheight() - 100)
        x = max(0, (root.winfo_screenwidth() - width) // 2)
        y = max(0, (root.winfo_screenheight() - height) // 2 - 25)
        root.geometry(f"{width}x{height}+{x}+{y}")
        root.minsize(min(540, width), min(490, height))
        root.resizable(True, True)

        self.icon = tk.PhotoImage(master=root, width=32, height=32)
        self.icon.put(colors["bg"], to=(0, 0, 32, 32))
        for color, box in [
            (colors["accent"], (5, 5, 15, 15)),
            ("#7c3aed", (18, 5, 28, 15)),
            (colors["success"], (5, 18, 15, 28)),
            ("#e7af37", (18, 18, 28, 28)),
        ]:
            self.icon.put(color, to=box)
        root.iconphoto(True, self.icon)

        # A placed wrapper leaves the main app's root grid weights untouched.
        self.frame = tk.Frame(root, background=colors["panel"], padx=30, pady=26,
                              highlightthickness=1, highlightbackground=colors["border"])
        self.frame.place(relx=.5, rely=.5, anchor="center")
        self.frame.columnconfigure(0, weight=1)
        tk.Label(self.frame, text="PayloadLab", background=colors["panel"],
                 foreground=colors["text"], font=(heading_family, 23)).grid(
                     row=0, column=0, sticky="w")
        tk.Label(self.frame, text="Welcome! Enter your name to begin.",
                 background=colors["panel"], foreground=colors["muted"],
                 font=(font_family, 11)).grid(row=1, column=0, sticky="w", pady=(3, 24))
        tk.Label(self.frame, text="Enter your name", background=colors["panel"],
                 foreground=colors["text"], font=(heading_family, 11)).grid(
                     row=2, column=0, sticky="w", pady=(0, 8))
        self.entry = tk.Entry(self.frame, textvariable=self.name, width=28,
            font=(font_family, 12), background=colors["input"], foreground=colors["text"],
            insertbackground=colors["accent"], relief="flat", highlightthickness=2,
            highlightbackground=colors["border"], highlightcolor=colors["accent"])
        self.entry.grid(row=3, column=0, sticky="ew", ipady=7)
        tk.Label(self.frame, textvariable=self.error, background=colors["panel"],
                 foreground=colors["error"], font=(font_family, 10), anchor="w",
                 justify="left", wraplength=390, height=2).grid(
                     row=4, column=0, sticky="ew", pady=(5, 4))
        if button_factory is None:
            self.continue_button = tk.Button(self.frame, text="Continue", command=self.submit,
                background=colors["accent"], foreground="white", relief="flat",
                font=(heading_family, 11), pady=9, cursor="hand2")
        else:
            self.continue_button = button_factory(self.frame, text="Continue", command=self.submit,
                                                   width=300, height=42, primary=True, tone="blue")
        self.continue_button.grid(row=5, column=0, sticky="ew")
        self.entry.bind("<Return>", self.submit)
        self.name.trace_add("write", lambda *_: self.error.set(""))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.focus_id = root.after(100, self.entry.focus_set)

    def _cancel_focus(self):
        if self.focus_id is not None:
            try:
                self.root.after_cancel(self.focus_id)
            except tk.TclError:
                pass
            self.focus_id = None

    def submit(self, event=None):
        if self.submitted or self.closed:
            return "break"
        try:
            name = clean_display_name(self.name.get())
        except ValueError as error:
            self.error.set(str(error))
            self.entry.focus_set()
            return "break"
        self.submitted = True
        self._cancel_focus()
        self.frame.destroy()
        self.application = self.on_continue(name)
        return "break"

    def close(self):
        if not self.closed and not self.submitted:
            self.closed = True
            self._cancel_focus()
            self.root.destroy()
