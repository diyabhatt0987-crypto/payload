"""Batch & charts interface; the main GUI only calls this module's builder."""

import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog

from payloadlab import api as lab


def _api():
    import advanced_tools
    return advanced_tools


class AdvancedToolsPanel:
    """Owns its results and cooperative cancellation without changing core state."""

    def __init__(self, app, book):
        self.app = app
        self.paths = ()
        self.batch_report = self.perf_report = None
        self.cancel_event = self.active_kind = None
        self.method_labels = {app.METHOD_LABELS.get(name, name): name for name in lab.METHODS}
        self.batch_method = tk.StringVar(value=app.METHOD_LABELS.get("base64", "base64"))
        self.batch_key = tk.StringVar(value="lab-key")
        self.output_parent = tk.StringVar(value=str(lab.config.REPORTS_DIR / "batches"))
        self.batch_files_label = tk.StringVar(value="No files selected (maximum 25).")
        self.batch_detail = tk.StringVar(value="Choose files and an output folder, then Start batch.")
        self.perf_key = tk.StringVar(value="lab-key")
        self.repeats = tk.StringVar(value="5")
        self.metric = tk.StringVar(value="Output bytes")
        self.perf_summary = tk.StringVar(value="No benchmark yet.")
        self.page = ttk.Frame(book, padding=6)
        self.page.columnconfigure(0, weight=1)
        self.page.rowconfigure(0, weight=1)
        book.add(self.page, text="Batch & charts")
        self.tabs = ttk.Notebook(self.page)
        self.tabs.grid(row=0, column=0, sticky="nsew")
        self._build_batch()
        self._build_performance()

    def _cancel_button(self, parent):
        button = self.app._button(parent, "Cancel", self.cancel, 105, tone="rose")
        self.app.controls[:] = [(widget, state) for widget, state in self.app.controls if widget is not button]
        button.set_enabled(False)
        return button

    def _start(self, kind, title, action, callback):
        if self.app.busy:
            self.app.status.show("A task is already running", "Wait for it to finish.", kind="warning")
            return False
        event = threading.Event()
        def work():
            try:
                return True, action(event)
            except Exception as error:
                return False, error
        def done(result):
            self.cancel_event = self.active_kind = None
            self.batch_cancel.set_enabled(False)
            self.perf_cancel.set_enabled(False)
            ok, value = result
            if ok:
                callback(value)
            else:
                self.app.status.show(f"{title} failed", str(value), kind="error")
        accepted = self.app.run_job(title, work, done)
        if accepted:
            self.cancel_event, self.active_kind = event, kind
            (self.batch_cancel if kind == "batch" else self.perf_cancel).set_enabled(True)
        return accepted

    def cancel(self):
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.batch_cancel.set_enabled(False)
            self.perf_cancel.set_enabled(False)
            self.app.status.show("Cancellation requested", "The current operation will stop at its next safe checkpoint.", kind="warning")

    def _build_batch(self):
        page = ttk.Frame(self.tabs, padding=10)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(3, weight=1)
        self.tabs.add(page, text="Batch files")
        self.batch_page = page
        controls = ttk.Frame(page)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.app._button(controls, "Choose text files", self.choose_files, 170, tone="blue").pack(side="left", padx=(0, 12))
        ttk.Label(controls, text="Method").pack(side="left", padx=(0, 6))
        combo = self.app._combo(controls, self.batch_method, list(self.method_labels), 21)
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda event: self._batch_key_state())
        self.batch_key_frame = ttk.Frame(controls)
        ttk.Label(self.batch_key_frame, text="XOR key").pack(side="left", padx=(12, 5))
        self.app._entry(self.batch_key_frame, self.batch_key, 14, show="•").pack(side="left")
        self.app._button(controls, "Output folder", self.choose_output, 155).pack(side="right")
        ttk.Label(page, textvariable=self.batch_files_label, style="Muted.TLabel", wraplength=1050).grid(
            row=1, column=0, sticky="w", pady=(0, 5))
        actions = ttk.Frame(page)
        actions.grid(row=2, column=0, sticky="ew", pady=(0, 7))
        self.app._button(actions, "Start batch", self.start_batch, 140, True, tone="teal").pack(side="left", padx=(0, 6))
        self.batch_cancel = self._cancel_button(actions)
        self.batch_cancel.pack(side="left", padx=(0, 6))
        self.app._button(actions, "Open output folder", self.open_batch_output, 185).pack(side="left")
        ttk.Label(actions, textvariable=self.output_parent, style="Muted.TLabel", wraplength=630).pack(side="left", padx=12)
        frame, self.batch_tree = self.app._tree(page, [
            ("file", "Source file", 330), ("status", "Status", 130),
            ("input", "Input bytes", 115), ("output", "Output bytes", 125),
            ("restore", "Restored exactly", 150),
        ], height=6)
        frame.grid(row=3, column=0, sticky="nsew")
        self.batch_tree.bind("<<TreeviewSelect>>", self._batch_selected)
        ttk.Label(page, textvariable=self.batch_detail, style="Muted.TLabel", wraplength=1080).grid(
            row=4, column=0, sticky="w", pady=(7, 0))
        self._batch_key_state()

    def _batch_key_state(self):
        if self.method_labels.get(self.batch_method.get()) == "xor":
            self.batch_key_frame.pack(side="left")
        else:
            self.batch_key_frame.pack_forget()

    def choose_files(self):
        paths = filedialog.askopenfilenames(parent=self.app.root, title="Choose up to 25 UTF-8 text files",
            filetypes=[("Text and scripts", ("*.txt", "*.py", "*.md", "*.json", "*.ps1", "*.sh")), ("All files", "*.*")])
        if not paths:
            return
        if len(paths) > 25:
            raise ValueError("Choose at most 25 files for one batch.")
        self.paths = tuple(Path(path) for path in paths)
        names = ", ".join(path.name for path in self.paths[:3])
        self.batch_files_label.set(f"{len(self.paths)}/25 files: {names}" + (" …" if len(self.paths) > 3 else ""))

    def choose_output(self):
        path = filedialog.askdirectory(parent=self.app.root, title="Choose parent folder for batch output")
        if path:
            self.output_parent.set(path)

    def start_batch(self):
        if not self.paths:
            raise ValueError("Choose one or more UTF-8 text files first.")
        method = self.method_labels.get(self.batch_method.get())
        if method is None:
            raise ValueError("Choose a method from the list.")
        paths, parent = self.paths, Path(self.output_parent.get()).expanduser()
        key = self.batch_key.get() if method == "xor" else None
        self._start("batch", "Processing text files", lambda event: _api().run_batch(
            paths, [method], key=key, output_parent=parent, chunk_size=3, noise_count=1,
            toolkit=lab, cancel_event=event), self._batch_done)

    def _batch_done(self, report):
        self.batch_report = report
        self.batch_tree.delete(*self.batch_tree.get_children())
        for index, row in enumerate(report["rows"]):
            restored = row.get("restored_exactly")
            self.batch_tree.insert("", "end", iid=str(index), values=(
                row["source_name"], row["status"],
                row.get("input_bytes") if row.get("input_bytes") is not None else "—",
                row.get("output_bytes") if row.get("output_bytes") is not None else "—",
                "Yes" if restored is True else "No" if restored is False else "—"))
        counts = report["summary"]
        location = report.get("summary_json_path") or report["output_directory"]
        notice = report.get("notice") or ""
        label = "Summary" if report.get("summary_json_path") else "Output"
        detail = f"{counts['succeeded']}/{counts['total']} succeeded · {counts['failed']} failed · {counts['cancelled']} cancelled. {label}: {location}"
        self.batch_detail.set(detail + (f" · {notice}" if notice else ""))
        self.app.status.show("Batch finished", self.batch_detail.get(),
                             kind="warning" if counts["failed"] or counts["cancelled"] or notice else "success")

    def _batch_selected(self, event=None):
        selected = self.batch_tree.selection()
        if selected and self.batch_report is not None:
            row = self.batch_report["rows"][int(selected[0])]
            self.batch_detail.set(row.get("error") or str(row.get("output_path") or row["source_path"]))

    def open_batch_output(self):
        if self.batch_report is None:
            raise ValueError("Run a batch first.")
        self.app._open_local_path(Path(self.batch_report["output_directory"]))

    def _build_performance(self):
        page = ttk.Frame(self.tabs, padding=10)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        self.tabs.add(page, text="Performance")
        self.performance_page = page
        actions = ttk.Frame(page)
        actions.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        ttk.Label(actions, text="Repeats").pack(side="left", padx=(0, 5))
        repeat = ttk.Spinbox(actions, from_=1, to=15, textvariable=self.repeats, width=4)
        repeat.pack(side="left")
        self.app.controls.append((repeat, "normal"))
        ttk.Label(actions, text="XOR key").pack(side="left", padx=(12, 5))
        self.app._entry(actions, self.perf_key, 14, show="•").pack(side="left")
        self.app._button(actions, "Benchmark all", self.start_benchmark, 170, True, tone="teal").pack(side="left", padx=10)
        self.perf_cancel = self._cancel_button(actions)
        self.perf_cancel.pack(side="left")
        ttk.Label(actions, textvariable=self.perf_summary, style="Muted.TLabel").pack(side="left", padx=12)
        area = ttk.Panedwindow(page, orient="vertical")
        area.grid(row=1, column=0, sticky="nsew")
        self.perf_panes = area
        self._perf_layout_height = None
        self.perf_input = self.app._editor(area, "Benchmark input", height=3)
        self.perf_input.set_value(lab.SAMPLE_TEXT)
        self.app._button(self.perf_input.toolbar, "Use Encode input", lambda: self.perf_input.set_value(
            self.app.encoding_input.get_value()), 170, tone="purple").pack(side="left", padx=3)
        self.app._button(self.perf_input.toolbar, "Sample", lambda: self.perf_input.set_value(lab.SAMPLE_TEXT), 100).pack(side="left", padx=3)
        results = ttk.Frame(area)
        results.columnconfigure(0, weight=1)
        results.rowconfigure(1, weight=1)
        bar = ttk.Frame(results)
        bar.grid(row=0, column=0, sticky="ew", pady=(5, 6))
        ttk.Label(bar, text="Chart").pack(side="left", padx=(0, 6))
        metric = self.app._combo(bar, self.metric, ["Output bytes", "Encode ms", "Decode ms"], 17)
        metric.pack(side="left")
        metric.bind("<<ComboboxSelected>>", self._draw_chart)
        for kind in ("csv", "html", "svg"):
            self.app._button(bar, "Save " + kind.upper(), lambda kind=kind: self.export_benchmark(kind), 115).pack(side="left", padx=4)
        data = ttk.Panedwindow(results, orient="horizontal")
        data.grid(row=1, column=0, sticky="nsew")
        frame, self.perf_tree = self.app._tree(data, [
            ("method", "Method", 150), ("bytes", "Bytes", 100), ("ratio", "Ratio", 90),
            ("encode", "Enc ms", 100), ("decode", "Dec ms", 100), ("status", "Status", 100),
        ], height=4)
        self.perf_tree.bind("<<TreeviewSelect>>", self._perf_selected)
        chart = ttk.Frame(data)
        chart.columnconfigure(0, weight=1)
        chart.rowconfigure(0, weight=1)
        self.chart = tk.Canvas(chart, background="#ffffff", highlightthickness=1, highlightbackground="#d7e1d9")
        self.chart.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(chart, orient="vertical", command=self.chart.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.chart.configure(yscrollcommand=scroll.set)
        self.chart.bind("<Configure>", self._draw_chart)
        data.add(frame, weight=1)
        data.add(chart, weight=1)
        area.add(self.perf_input, weight=1)
        area.add(results, weight=3)
        area.bind("<Configure>", self._size_performance_panes, add="+")

    def _size_performance_panes(self, event=None):
        height = self.perf_panes.winfo_height()
        if height < 180 or height == self._perf_layout_height:
            return
        self._perf_layout_height = height
        try:
            self.perf_panes.sashpos(0, max(105, min(130, int(height * .28))))
        except tk.TclError:
            pass

    def start_benchmark(self):
        try:
            repeats = int(self.repeats.get())
        except ValueError as error:
            raise ValueError("Repeats must be a whole number from 1 to 15.") from error
        if not 1 <= repeats <= 15:
            raise ValueError("Repeats must be from 1 to 15.")
        text, key = self.perf_input.get_value(), self.perf_key.get()
        self._start("performance", "Benchmarking text methods", lambda event: _api().benchmark_text(
            text, methods=None, key=key, repeats=repeats, toolkit=lab, cancel_event=event), self._perf_done)

    @staticmethod
    def _number(value, decimals=3):
        return "—" if value is None else f"{value:,.{decimals}f}"

    def _perf_done(self, report):
        self.perf_report = report
        self.perf_tree.delete(*self.perf_tree.get_children())
        for index, row in enumerate(report["rows"]):
            self.perf_tree.insert("", "end", iid=str(index), values=(
                row["method"], row.get("output_bytes") if row.get("output_bytes") is not None else "—",
                self._number(row.get("size_ratio"), 2), self._number(row.get("encode_ms")),
                self._number(row.get("decode_ms")), row["status"]))
        summary = report["summary"]
        self.perf_summary.set(f"{summary['succeeded']}/{summary['total']} completed · {report['input_bytes']:,} input bytes")
        self._draw_chart()
        clean = report.get("completed") and not summary.get("failed", 0) and not summary.get("cancelled", 0)
        self.app.status.show("Benchmark finished", "Timings are measurements on this computer, not detection scores.",
                             kind="success" if clean else "warning")

    def _perf_selected(self, event=None):
        selected = self.perf_tree.selection()
        if selected and self.perf_report is not None and not self.app.busy:
            row = self.perf_report["rows"][int(selected[0])]
            self.app.status.show(row["method"], row.get("error") or
                f"Exact restoration: {row.get('restored_exactly')} · {row.get('repeats', 0)} measured repeats.")

    def _draw_chart(self, event=None):
        if not hasattr(self, "chart"):
            return
        canvas = self.chart
        width = max(320, canvas.winfo_width())
        canvas.delete("all")
        report = self.perf_report
        if report is None:
            canvas.create_text(width / 2, 65, text="Run a benchmark to compare methods.", fill="#5c6d63", width=width - 40)
            return
        metric = {"Output bytes": "output_bytes", "Encode ms": "encode_ms", "Decode ms": "decode_ms"}[self.metric.get()]
        rows = [row for row in report["rows"] if row["status"] == "ok"]
        maximum = max([float(row[metric]) for row in rows] + [0.0])
        if metric == "output_bytes":
            maximum = max(maximum, float(report["input_bytes"]))
        maximum = maximum if maximum > 0 else 1.0
        left, top = 130, 38
        available_height = canvas.winfo_height()
        row_height = max(20, min(24, (available_height - top - 12) // max(1, len(rows)))) if available_height > 100 else 24
        bar_height = min(18, row_height - 5)
        plot = max(100, width - left - 85)
        canvas.create_text(12, 15, anchor="w", text=self.metric.get(), fill="#26352d", font=("Segoe UI", 10, "bold"))
        if metric == "output_bytes" and report["input_bytes"]:
            x = left + plot * report["input_bytes"] / maximum
            canvas.create_line(x, 29, x, top + len(rows) * row_height, fill="#15803d", dash=(3, 3))
            canvas.create_text(width - 12, 15, anchor="e", text=f"Input: {report['input_bytes']:,} B", fill="#15803d")
        for index, row in enumerate(rows):
            y = top + index * row_height
            value = float(row[metric])
            canvas.create_text(12, y + bar_height / 2, anchor="w", text=row["method"], fill="#26352d")
            canvas.create_rectangle(left, y, left + plot * value / maximum, y + bar_height, fill="#bcd0ff", outline="#2f62e8")
            label = f"{int(value):,}" if metric == "output_bytes" else f"{value:.3f}"
            canvas.create_text(left + plot + 7, y + bar_height / 2, anchor="w", text=label, fill="#26352d")
        height = top + len(rows) * row_height + 12
        if len(rows) != len(report["rows"]):
            height += 18
            canvas.create_text(12, height - 8, anchor="w", text="Failed/cancelled methods have no measurement.", fill="#925d19")
        canvas.configure(scrollregion=(0, 0, width, max(100, height)))

    def export_benchmark(self, kind):
        report = self.perf_report
        if report is None:
            raise ValueError("Run a benchmark first.")
        metric = {"Output bytes": "size", "Encode ms": "encode", "Decode ms": "decode"}[self.metric.get()]
        writers = {"csv": _api().write_benchmark_csv, "html": _api().write_benchmark_html}
        if kind == "svg":
            writer = lambda path: _api().write_benchmark_svg(report, path, metric=metric)
        elif kind in writers:
            writer = lambda path: writers[kind](report, path)
        else:
            raise ValueError("Choose CSV, HTML or SVG export.")
        self.app._save_tool_data("Save benchmark " + kind.upper(), "." + kind, writer)


def create_advanced_tools(app, book):
    """Add exactly one Project-tools tab and return its independent controller."""
    return AdvancedToolsPanel(app, book)
