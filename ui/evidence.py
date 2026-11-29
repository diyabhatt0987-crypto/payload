"""Disposable evidence-screen rendering, separate from the main interface."""

import json
import os
import sys
import threading
from pathlib import Path

from payloadlab import api as lab
from .capture import window_capture_job


class EvidenceScreen:
    """Show one fixed saved fixture in a disposable screenshot-only process."""

    def __init__(self, app, folder, name):
        self.app, self.root = app, app.root
        self.folder, self.name = Path(folder), name
        app.demo_mode = True
        self.root.after(120, self.prepare)

    def read(self, name):
        return json.loads((self.folder / name).read_text(encoding="utf-8"))

    def result(self, report):
        lab.validate_report(report)
        self.app.model.report = report
        return {"report": report, "output": report["results"][0]["output"], "notice": ""}

    def prepare(self):
        if self.app.busy:
            self.root.after(60, self.prepare)
            return
        try:
            self.render()
            self.root.lift()
            self.root.focus_force()
            self.root.update_idletasks()
            self.root.update()
            self.root.after(250, self.capture)
        except Exception as error:
            self.abort(error)

    def render(self):
        a, name = self.app, self.name
        if name in ("01_base64", "02_xor_unicode"):
            xor = name == "02_xor_unicode"
            data = self.result(self.read("xor_demo.json" if xor else "base64_demo.json"))
            a.tabs.select(a.encoding_page)
            a.enc_method.set("XOR (hex)" if xor else "Base64")
            a.enc_key.set("lab-key" if xor else "")
            a._encoding_key_state()
            a.encoding_input.set_value(data["report"]["original"])
            a._transform_done(data, a.encoding_output, "encoding")
        elif name == "03_layers":
            data = self.result(self.read("layered_demo.json"))
            a.tabs.select(a.obfuscation_page)
            a.layer_methods[:] = ["rot13", "base64"]
            a._render_layers()
            a.obf_options.grid()
            a.obf_more_button.set_text("Less options")
            a.obfuscation_input.set_value(data["report"]["original"])
            a._transform_done(data, a.obfuscation_output, "obfuscation")
        elif name == "04_keyword_comparison":
            data = self.result(self.read("comparison.json"))
            a.tabs.select(a.testing_page)
            a.testing_input.set_value(lab.SAMPLE_TEXT)
            a._comparison_done(data)
        elif name == "05_saved_bundle_restore":
            a.tabs.select(a.reports_page)
            a.report_views.select(a.bundles_report_view)
            a.bundle_path.set(str(self.folder / "layered_bundle.json"))
            restored = a.model.restore(self.folder / "layered_bundle.json")
            a._decoded_done(restored, a.report_preview, verified=True)
        elif name in ("06_binary_bytes", "07_fixed_behavior", "09_workflow", "10_architecture"):
            a.tabs.select(a.tools_page)
            if name == "06_binary_bytes":
                a.tools_book.select(a.binary_page)
                a.model.load_binary(self.folder / "sample_all_bytes.bin")
                a.model.binary_bundle = lab.read_binary_bundle(self.folder / "binary_bundle.json")
                a.model.restore_binary()
                a._binary_encoded_done(a.model.binary_bundle)
            elif name == "07_fixed_behavior":
                a.tools_book.select(a.behavior_page)
                report = lab.validate_behavior_report(self.read("behavior.json"))
                a.behavior_demo.set(report["demo_label"])
                a._behavior_source()
                a.behavior_pipeline.set("Insertion + Base64")
                a.model.behavior_report = report
                a._behavior_done(report)
            else:
                a.tools_book.select(a.diagram_page)
                a.diagram_kind.set("Workflow" if name == "09_workflow" else "Architecture")
                a.draw_project_diagram()
                a.status.show("Diagram ready", "SVG and HTML copies are included in the evidence folder.", kind="success")
        elif name == "11_executable_strings":
            a.tabs.select(a.tools_page)
            a.tools_book.select(a.static_analysis_page)
            a.static_book.select(a.strings_page)
            a.strings_encoding.set("ASCII")
            a.strings_minimum.set("6")
            a.strings_path = Path(sys.executable)
            a.strings_target_label.set(f"Selected: {a.strings_path.name}")
            a._strings_done(self.read("executable_strings.json"))
        elif name == "12_yara_static":
            a.tabs.select(a.tools_page)
            a.tools_book.select(a.static_analysis_page)
            a.static_book.select(a.yara_page)
            a.sample_yara_rules()
            a.yara_target_path = self.folder / "sample_text.txt"
            a.yara_target_data = None
            a.yara_source_name = "sample_text.txt"
            a.yara_target_label.set("Target file: sample_text.txt")
            info = self.read("yara_engine.json")
            if info["available"]:
                a._yara_scan_done(self.read("yara_scan.json"))
            else:
                a.yara_engine_label.set("YARA unavailable")
                a.status.show("Optional engine unavailable", info["detail"], kind="warning")
        else:
            a.tabs.select(a.testing_page)
            report = self.read("self_tests.json")
            if report.get("all_passed") is not True:
                raise ValueError("The saved self-test did not pass.")
            a.model.self_test = report
            a._self_test_done(report)

    def capture(self):
        try:
            save = window_capture_job(self.root, self.folder / f"{self.name}.png", restore_minimized=True)
        except Exception as error:
            self.abort(error)
            return
        def worker():
            try:
                path = save()
                print(str(path), flush=True)
                # Only this disposable evidence process exits here. Ending it
                # after the GDI writer closes avoids inactive-window Tk timers.
                os._exit(0)
            except Exception as error:
                print(str(error), file=sys.stderr, flush=True)
                os._exit(1)
        threading.Thread(target=worker, name="Evidence-capture", daemon=False).start()

    def abort(self, error):
        print(str(error), file=sys.stderr, flush=True)
        self.app.request_close()
