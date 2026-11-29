"""Prepare an owned-window capture on the Tk thread before saving in a worker."""
from functools import partial
import tkinter as tk

from payloadlab.binary_tools import write_binary_output
from payloadlab.screenshots import MAX_SCREENSHOT_PIXELS, capture_window_png


def window_capture_job(root, path, window_id=None, include_frame=True, restore_minimized=False):
    window_id = int(root.winfo_id()) if window_id is None else int(window_id)
    if root.tk.call("tk", "windowingsystem") != "x11":
        return partial(capture_window_png, window_id, path, include_frame, restore_minimized)

    # Tk resolves only windows that belong to this application.
    widget = root.nametowidget(root.winfo_pathname(window_id))
    if restore_minimized and widget.winfo_toplevel().state() == "iconic":
        widget.winfo_toplevel().deiconify()
        widget.update_idletasks()
    if not widget.winfo_viewable():
        raise ValueError("Restore the application window before saving a screenshot.")
    if widget.winfo_width() * widget.winfo_height() > MAX_SCREENSHOT_PIXELS:
        raise ValueError("Screenshot size exceeds the supported limit.")
    root.tk.call("package", "require", "img::window")
    photo = tk.PhotoImage(master=root, format="window", data=str(widget))
    png = root.tk.call(str(photo), "data", "-format", "png")
    return partial(write_binary_output, png, path)
