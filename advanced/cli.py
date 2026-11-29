"""Terminal menus for the separately implemented advanced tools."""
from pathlib import Path

import advanced_tools as extra
from payloadlab import cli as frontend


def _batch(lab, state):
    while True:
        choice = frontend.menu("Batch text files", [
            ("run", "Process selected UTF-8 text files"),
            ("show", "Show the last batch summary"),
        ])
        if choice is None:
            return
        try:
            if choice == "show":
                report = state.get("batch_report")
                if report is None:
                    print("Run a batch first.")
                else:
                    _show_batch(report)
                continue
            methods = frontend.choose_methods(multiple=True)
            if methods is None:
                continue
            key = frontend.read_key(methods)
            print("Enter one UTF-8 text file path at a time. Enter an empty line to finish.")
            paths = []
            while len(paths) < 25:
                value = input(f"File {len(paths) + 1}: ").strip()
                if not value:
                    break
                paths.append(Path(value).expanduser())
            if not paths:
                print("No files selected.")
                continue
            parent = input("Output parent folder (Enter uses reports/batches): ").strip()
            report = extra.run_batch(paths, methods, key=key,
                output_parent=Path(parent).expanduser() if parent else lab.config.REPORTS_DIR / "batches",
                chunk_size=state.get("chunk_size", 3), noise_count=state.get("noise_count", 1), toolkit=lab)
            state["batch_report"] = report
            _show_batch(report)
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not complete batch processing: {error}")


def _show_batch(report):
    print("\n--- Batch summary ---")
    for row in report["rows"]:
        print(f"{row['index']}. {row['source_name']}: {row['status']}")
        if row.get("error"):
            print("  ", row["error"])
    summary = report["summary"]
    print(f"Succeeded: {summary['succeeded']} | Failed: {summary['failed']} | Cancelled: {summary['cancelled']}")
    print("Output folder:", report["output_directory"])
    print("Summary JSON:", report["summary_json_path"])
    print("Summary CSV:", report["summary_csv_path"])
    if report.get("notice"):
        print(report["notice"])


def _show_benchmark(report):
    print("\n--- In-memory performance comparison ---")
    print(f"{'Method':<14} {'Output bytes':>13} {'Encode ms':>12} {'Decode ms':>12}")
    for row in report["rows"]:
        if row["status"] == "ok":
            print(f"{row['method']:<14} {row['output_bytes']:>13,} {row['encode_ms']:>12.4f} {row['decode_ms']:>12.4f}")
        else:
            print(f"{row['method']}: {row['status']} {row.get('error', '')}")
    print("Times are measured medians for this input and computer; file I/O is excluded.")
    if report.get("cancelled") or report.get("time_limit_reached"):
        print("This is a partial comparison.")


def _performance(lab, state):
    while True:
        choice = frontend.menu("Performance and charts", [
            ("run", "Benchmark all methods"), ("show", "Show last comparison"),
            ("json", "Save JSON"), ("csv", "Save CSV"),
            ("html", "Save HTML dashboard"), ("svg", "Save a chart as SVG"),
        ])
        if choice is None:
            return
        try:
            if choice == "run":
                text = frontend.read_text_input()
                if text is None:
                    continue
                key = frontend.read_key(["xor"])
                repeats = frontend.read_integer("Measured repeats", 5, 15)
                report = extra.benchmark_text(text, key=key, repeats=repeats, toolkit=lab)
                state["benchmark_report"] = report
                _show_benchmark(report)
                continue
            report = state.get("benchmark_report")
            if report is None:
                print("Run a benchmark first.")
            elif choice == "show":
                _show_benchmark(report)
            elif choice == "json":
                frontend.save_data(report, "benchmark", writer=extra.write_benchmark_json)
            elif choice in {"csv", "html"}:
                writer = extra.write_benchmark_csv if choice == "csv" else extra.write_benchmark_html
                frontend.save_data(report, "benchmark", file_format=choice, writer=writer)
            else:
                metric = frontend.menu("Chart metric", [("size", "Output bytes"), ("encode", "Encoding time"), ("decode", "Decoding time")])
                if metric is not None:
                    frontend.save_data(report, f"benchmark_{metric}", file_format="svg",
                        writer=lambda value, path: extra.write_benchmark_svg(value, path, metric=metric))
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not complete performance action: {error}")


def advanced_tools_menu(lab, state):
    while True:
        choice = frontend.menu("Batch and performance tools", [
            ("batch", "Batch text files"), ("performance", "Performance comparison and charts"),
        ])
        if choice is None:
            return
        if choice == "batch":
            _batch(lab, state)
        else:
            _performance(lab, state)
