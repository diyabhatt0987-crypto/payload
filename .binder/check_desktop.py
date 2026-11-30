"""Fail the browser image build if the desktop or its native tools cannot start."""
import sys
import tempfile
from pathlib import Path
import tkinter as tk

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gui import start_desktop
from payloadlab import api as lab
from ui.capture import window_capture_job

root = tk.Tk()
try:
    welcome = start_desktop(root)
    welcome.name.set("Demo")
    welcome.submit()
    root.update()
    app = welcome.application
    for tab in app.tabs.tabs():
        app.tabs.select(tab)
        root.update()
    # Simulate a short browser desktop, including the fixed tab bar and status panel.
    app.tabs.select(app.encoding_page)
    root.minsize(640, 320)
    root.geometry("1120x420+0+0")
    root.update()
    viewport = app.encoding_page.canvas
    assert app.encoding_page.scrollbar.winfo_ismapped()
    assert viewport.yview()[1] < 1
    for editor in (app.encoding_input, app.encoding_output):
        assert editor.text.winfo_height() >= editor.text.winfo_reqheight()
    if root.tk.call("tk", "windowingsystem") == "x11":
        viewport.event_generate("<Button-5>")
    else:
        viewport.event_generate("<MouseWheel>", delta=-120)
    root.update()
    assert viewport.yview()[0] > 0
    viewport.yview_moveto(1)
    root.update()
    assert app.encoding_output.text.winfo_rooty() < viewport.winfo_rooty() + viewport.winfo_height()
    viewport.yview_moveto(0)
    report = lab.build_report("Hello Diya", [["base64"]])
    assert lab.restore_bundle(report["results"][0]["bundle"]) == "Hello Diya"
    assert lab.yara_status()["available"]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "window.png"
        window_capture_job(root, path)()
        assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
finally:
    root.destroy()
