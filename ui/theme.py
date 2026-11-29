"""Shared natural-light palette and runtime font selection."""

from tkinter import font as tkfont

COLORS = {
    "bg": "#f6f8f4", "panel": "#ffffff", "input": "#ffffff",
    "border": "#d7e1d9", "accent": "#2f62e8", "text": "#26352d",
    "muted": "#5c6d63", "hover": "#e4edff", "success": "#15803d",
    "error": "#b83e50", "warning": "#925d19", "disabled": "#edf1ec",
}

BUTTON_TONES = {
    "neutral": {"color": "#637368", "text": "#3d4e43", "soft": "#ffffff",
                "hover": "#eff4ed", "deep": "#32473b", "border": "#cbd9cd"},
    "blue": {"color": "#2f62e8", "text": "#2553c6", "soft": "#dfeaff",
             "hover": "#ccdeff", "deep": "#2553c6", "border": "#a9c3fb"},
    "teal": {"color": "#15803d", "text": "#17683b", "soft": "#ddf3e5",
             "hover": "#c5eacf", "deep": "#126732", "border": "#9fd4af"},
    "purple": {"color": "#7c3aed", "text": "#6a35b3", "soft": "#ece2fc",
               "hover": "#dfcff8", "deep": "#6930c3", "border": "#c9b1ed"},
    "rose": {"color": "#c34b60", "text": "#aa364d", "soft": "#fde8ee",
             "hover": "#fad4df", "deep": "#a93850", "border": "#efb5c3"},
    "amber": {"color": "#e7af37", "text": "#8d5e16", "soft": "#fff0cc",
              "hover": "#ffe3a0", "deep": "#925d19", "border": "#edcb7c"},
}

FONT_FAMILY = "Segoe UI"

HEADING_FAMILY = "Segoe UI Semibold"

UI_FONT = (FONT_FAMILY, 11)

BUTTON_FONT = (HEADING_FAMILY, 11)

CODE_FONT = ("Cascadia Mono", 10)


def resolve_fonts(root):
    """Use installed native fonts, with portable fallbacks and no downloads."""
    global FONT_FAMILY, HEADING_FAMILY, UI_FONT, BUTTON_FONT, CODE_FONT
    available = set(tkfont.families(root))
    FONT_FAMILY = next((name for name in ("Segoe UI Variable Text", "Segoe UI", "Calibri")
                        if name in available), "TkDefaultFont")
    HEADING_FAMILY = "Segoe UI Semibold" if "Segoe UI Semibold" in available else FONT_FAMILY
    code_family = "Cascadia Mono" if "Cascadia Mono" in available else "Consolas"
    UI_FONT = (FONT_FAMILY, 11)
    BUTTON_FONT = (HEADING_FAMILY, 11)
    CODE_FONT = (code_family, 10)
