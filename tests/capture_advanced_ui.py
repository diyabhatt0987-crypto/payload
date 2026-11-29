"""Capture one completed advanced-tools screen in a disposable test process."""
import argparse
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import gui


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("screen", choices=["batch", "performance"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    folder = args.folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    gui.lab.config.REPORTS_DIR = folder
    gui.lab.config.HISTORY_DIR = folder / "isolated_history"
    gui.enable_native_dpi()
    root = gui.tk.Tk()
    app = gui.PayloadLabApp(root)
    panel = app.advanced_tools
    previous = gui.lab.build_report("Previous text result", [["base64"]], keywords=[])
    started = time.monotonic()

    def fail(error):
        print(str(error), file=sys.stderr, flush=True)
        os._exit(1)

    def capture():
        try:
            assert app.model.report is previous
            assert app.model.decoded_text == "Previous decoded text"
            root.lift()
            root.focus_force()
            root.update_idletasks()
            root.update()
            hwnd = int(root.winfo_id())
            def worker():
                try:
                    path = gui.lab.capture_window_png(hwnd, folder / f"{args.screen}.png", restore_minimized=True)
                    print(f"Verified {args.screen} GUI and retained existing model state: {path}", flush=True)
                    os._exit(0)
                except Exception as error:
                    fail(error)
            root.after(150, lambda: threading.Thread(target=worker, daemon=False).start())
        except Exception as error:
            fail(error)

    def finished():
        if app.busy:
            if time.monotonic() - started > 20:
                fail("GUI test timed out")
            root.after(50, finished)
            return
        try:
            if args.screen == "batch":
                assert panel.batch_report["summary"]["succeeded"] == 3
            else:
                assert panel.perf_report["summary"]["succeeded"] == 7
            assert panel.cancel_event is None and panel.active_kind is None
            capture()
        except Exception as error:
            fail(error)

    def start():
        if app.busy:
            root.after(50, start)
            return
        try:
            app.model.report = previous
            app.model.decoded_text = "Previous decoded text"
            app.tabs.select(app.tools_page)
            app.tools_book.select(panel.page)
            if args.screen == "batch":
                panel.tabs.select(panel.batch_page)
                panel.paths = tuple(folder / "sample_inputs" / name for name in ("english.txt", "unicode.txt", "empty.txt"))
                panel.batch_files_label.set("3 files: english.txt, unicode.txt, empty.txt")
                panel.output_parent.set(str(folder / "gui_batches"))
                panel.start_batch()
            else:
                panel.tabs.select(panel.performance_page)
                panel.perf_input.set_value("नमस्ते 🌸 — Hello PayloadLab!")
                panel.metric.set("Encode ms")
                panel.start_benchmark()
            root.after(70, finished)
        except Exception as error:
            fail(error)

    root.after(150, start)
    root.mainloop()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
