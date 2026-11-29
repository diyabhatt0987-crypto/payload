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
    report = lab.build_report("Hello Diya", [["base64"]])
    assert lab.restore_bundle(report["results"][0]["bundle"]) == "Hello Diya"
    assert lab.yara_status()["available"]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "window.png"
        window_capture_job(root, path)()
        assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
finally:
    root.destroy()
