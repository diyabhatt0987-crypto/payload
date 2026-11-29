"""PayloadLab text microbenchmarks and standalone report exports.

This module never executes input text and never stores an XOR key or payload
contents in a benchmark report. Timings are machine-dependent observations.
"""

import csv
from datetime import datetime, timezone
import html
import importlib
import json
import math
from pathlib import Path
from statistics import median
from time import monotonic, perf_counter_ns


BENCHMARK_FORMAT = "payloadlab-text-benchmark"
BENCHMARK_VERSION = 1
from payloadlab.config import MAX_INPUT_CHARS, MAX_OUTPUT_CHARS, METHODS as _METHODS, METHOD_LABELS
MAX_REPEATS = 15
MAX_METHODS = 8
MAX_BENCHMARK_SECONDS = 8.0
METHODS = tuple(_METHODS)
MEASUREMENT_NOTE = (
    "Machine-dependent microbenchmark. Encode and decode values are medians "
    "of separately timed calls; one verified warmup is excluded. Sizes are UTF-8 "
    "bytes of encoded text. Inputs are data and are never executed."
)


def _safe_detail(value, key=None):
    text = str(value).encode("utf-8", errors="backslashreplace").decode("utf-8")
    if isinstance(key, str) and len(key) >= 4:
        text = text.replace(key, "[redacted key]")
    return "".join(character if character.isprintable() else repr(character)[1:-1] for character in text)[:500]


def _empty_row(method, input_bytes, status, repeats=0, detail="", error=None):
    return {
        "method": method, "status": status, "error": error, "detail": detail,
        "input_bytes": input_bytes, "output_bytes": None,
        "encode_ms": None, "decode_ms": None, "size_ratio": None,
        "restored_exactly": False if status == "error" else None,
        "repeats": repeats,
    }


def benchmark_text(text, methods=None, key=None, repeats=5, toolkit=None, cancel_event=None):
    """Benchmark independent single-layer methods with exact restoration checks.

    The eight-second wall budget is cooperative: it is checked between toolkit
    operations, so a single active toolkit call cannot be interrupted here.
    Missing/empty XOR keys yield a method error while other methods continue.
    A completed report means all requested methods were attempted, not that
    every method succeeded. Cancelled rows never masquerade as zero timings.
    """
    if not isinstance(text, str) or len(text) > MAX_INPUT_CHARS:
        raise ValueError(f"Input must be text of at most {MAX_INPUT_CHARS:,} characters.")
    try:
        input_bytes = len(text.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise ValueError("Input must contain valid UTF-8 text.") from error
    selected = list(METHODS) if methods is None else methods
    if not isinstance(selected, list) or not 1 <= len(selected) <= MAX_METHODS:
        raise ValueError(f"Methods must be a list of 1 to {MAX_METHODS} canonical method names.")
    if any(type(method) is not str or method not in METHODS for method in selected):
        raise ValueError("Choose only the supported canonical method names.")
    if len(set(selected)) != len(selected):
        raise ValueError("Choose each benchmark method only once.")
    selected = list(selected)
    if type(repeats) is not int or not 1 <= repeats <= MAX_REPEATS:
        raise ValueError(f"Repeats must be an integer from 1 to {MAX_REPEATS}.")
    if key is not None:
        if not isinstance(key, str):
            raise ValueError("The optional XOR key must be text.")
        try:
            key.encode("utf-8")
        except UnicodeEncodeError as error:
            raise ValueError("The XOR key must contain valid UTF-8 text.") from error
    if cancel_event is not None and not callable(getattr(cancel_event, "is_set", None)):
        raise ValueError("Cancellation must provide an is_set() method.")
    toolkit = importlib.import_module("payloadlab.api") if toolkit is None else toolkit
    if not callable(getattr(toolkit, "apply_layer", None)) or not callable(getattr(toolkit, "reverse_layer", None)):
        raise ValueError("The toolkit must provide apply_layer and reverse_layer.")

    started = monotonic()
    deadline = started + MAX_BENCHMARK_SECONDS
    rows = []
    stop = None

    def stop_reason():
        if cancel_event is not None and cancel_event.is_set():
            return "cancelled"
        return "time_limit" if monotonic() >= deadline else None

    def cancelled_row(method, completed=0):
        detail = "Cancelled by user." if stop == "cancelled" else "Stopped at the wall-time budget."
        return _empty_row(method, input_bytes, "cancelled", completed, detail=detail)

    def checked_output(output):
        if not isinstance(output, str) or len(output) > MAX_OUTPUT_CHARS:
            raise ValueError("The encoder did not return bounded text.")
        return len(output.encode("utf-8"))

    for method in selected:
        stop = stop or stop_reason()
        if stop:
            rows.append(cancelled_row(method))
            continue
        completed = 0
        try:
            # Warmup exercises both directions but makes no timing-clock calls.
            output, metadata = toolkit.apply_layer(text, method, key=key)
            output_bytes = checked_output(output)
            stop = stop_reason()
            if stop:
                rows.append(cancelled_row(method))
                continue
            restored = toolkit.reverse_layer(output, method, metadata, key=key)
            if not isinstance(restored, str) or restored != text:
                raise ValueError("Warmup did not restore the original text exactly.")
            stop = stop_reason()
            if stop:
                rows.append(cancelled_row(method))
                continue
            encode_samples, decode_samples = [], []
            for _ in range(repeats):
                stop = stop_reason()
                if stop:
                    break
                before = perf_counter_ns()
                output, metadata = toolkit.apply_layer(text, method, key=key)
                encode_ns = perf_counter_ns() - before
                if checked_output(output) != output_bytes:
                    raise ValueError("Encoded byte size changed between repetitions.")
                stop = stop_reason()
                if stop:
                    break
                before = perf_counter_ns()
                restored = toolkit.reverse_layer(output, method, metadata, key=key)
                decode_ns = perf_counter_ns() - before
                if not isinstance(restored, str) or restored != text:
                    raise ValueError("A repetition did not restore the original text exactly.")
                if encode_ns < 0 or decode_ns < 0:
                    raise ValueError("The measurement clock moved backwards.")
                stop = stop_reason()
                if stop:
                    break
                encode_samples.append(encode_ns / 1_000_000)
                decode_samples.append(decode_ns / 1_000_000)
                completed += 1
            if stop:
                rows.append(cancelled_row(method, completed))
            else:
                rows.append({
                    "method": method, "status": "ok", "error": None, "detail": "",
                    "input_bytes": input_bytes, "output_bytes": output_bytes,
                    "encode_ms": median(encode_samples), "decode_ms": median(decode_samples),
                    "size_ratio": output_bytes / input_bytes if input_bytes else None,
                    "restored_exactly": True, "repeats": completed,
                })
        except Exception as error:
            detail = _safe_detail(f"{type(error).__name__}: {error}", key)
            rows.append(_empty_row(method, input_bytes, "error", completed, detail=detail, error=detail))

    return {
        "format": BENCHMARK_FORMAT, "version": BENCHMARK_VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "methods": selected, "input_characters": len(text), "input_bytes": input_bytes,
        "requested_repeats": repeats, "warmup_runs": 1, "measurement_note": MEASUREMENT_NOTE,
        "time_limit_seconds": MAX_BENCHMARK_SECONDS,
        "elapsed_ms": max(0.0, (monotonic() - started) * 1000),
        "completed": stop is None, "cancelled": stop == "cancelled",
        "time_limit_reached": stop == "time_limit", "rows": rows,
        "summary": {
            "total": len(rows), "succeeded": sum(row["status"] == "ok" for row in rows),
            "failed": sum(row["status"] == "error" for row in rows),
            "cancelled": sum(row["status"] == "cancelled" for row in rows),
        },
    }


def validate_benchmark_report(report):
    """Check recorded data without rerunning a benchmark or importing the toolkit."""
    if not isinstance(report, dict) or report.get("format") != BENCHMARK_FORMAT:
        raise ValueError("This is not a text benchmark report.")
    if type(report.get("version")) is not int or report["version"] != BENCHMARK_VERSION:
        raise ValueError("Unsupported benchmark report version.")

    def integer(value, minimum=0, maximum=None):
        return type(value) is int and value >= minimum and (maximum is None or value <= maximum)

    def number(value):
        if type(value) not in (int, float):
            return False
        try:
            return math.isfinite(value) and value >= 0
        except OverflowError:
            return False

    def valid_text(value, maximum=2000):
        if not isinstance(value, str) or len(value) > maximum:
            return False
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return True

    created = report.get("created_utc")
    if not valid_text(created, 100):
        raise ValueError("Invalid benchmark timestamp.")
    try:
        timestamp = datetime.fromisoformat(created)
        if timestamp.tzinfo is None or timestamp.utcoffset().total_seconds() != 0:
            raise ValueError
    except (ValueError, OverflowError) as error:
        raise ValueError("Benchmark timestamp must include UTC.") from error
    methods = report.get("methods")
    if not isinstance(methods, list) or not 1 <= len(methods) <= MAX_METHODS:
        raise ValueError("Invalid benchmark method list.")
    if any(type(method) is not str or method not in METHODS for method in methods) or len(set(methods)) != len(methods):
        raise ValueError("Invalid or repeated benchmark method.")
    if not integer(report.get("input_characters"), maximum=MAX_INPUT_CHARS):
        raise ValueError("Invalid benchmark character count.")
    if not integer(report.get("input_bytes"), maximum=MAX_INPUT_CHARS * 4):
        raise ValueError("Invalid benchmark byte count.")
    if not report["input_characters"] <= report["input_bytes"] <= report["input_characters"] * 4:
        raise ValueError("UTF-8 byte and character counts are inconsistent.")
    if not integer(report.get("requested_repeats"), 1, MAX_REPEATS) or report.get("warmup_runs") != 1 or type(report.get("warmup_runs")) is not int:
        raise ValueError("Invalid benchmark repetition settings.")
    if not valid_text(report.get("measurement_note")) or not number(report.get("elapsed_ms")):
        raise ValueError("Invalid benchmark measurement metadata.")
    if not number(report.get("time_limit_seconds")) or report["time_limit_seconds"] == 0:
        raise ValueError("Invalid benchmark time budget.")
    for flag in ("completed", "cancelled", "time_limit_reached"):
        if type(report.get(flag)) is not bool:
            raise ValueError("Invalid benchmark completion status.")
    if report["cancelled"] and report["time_limit_reached"]:
        raise ValueError("Benchmark stop reasons are inconsistent.")
    if report["completed"] != (not report["cancelled"] and not report["time_limit_reached"]):
        raise ValueError("Benchmark completion flags are inconsistent.")
    rows = report.get("rows")
    if not isinstance(rows, list) or len(rows) != len(methods):
        raise ValueError("Benchmark rows do not match requested methods.")
    for method, row in zip(methods, rows):
        if not isinstance(row, dict) or row.get("method") != method:
            raise ValueError("Invalid benchmark row order.")
        status = row.get("status")
        if status not in ("ok", "error", "cancelled"):
            raise ValueError("Invalid benchmark method status.")
        if type(row.get("input_bytes")) is not int or row["input_bytes"] != report["input_bytes"]:
            raise ValueError("Benchmark input sizes are inconsistent.")
        if not integer(row.get("repeats"), maximum=report["requested_repeats"]) or not valid_text(row.get("detail")):
            raise ValueError("Invalid row repetition count or detail.")
        if status == "ok":
            if row["repeats"] != report["requested_repeats"] or row.get("restored_exactly") is not True:
                raise ValueError("Successful benchmark row is incomplete.")
            if not integer(row.get("output_bytes"), maximum=MAX_OUTPUT_CHARS * 4) or not number(row.get("encode_ms")) or not number(row.get("decode_ms")):
                raise ValueError("Successful benchmark measurements are invalid.")
            ratio = row.get("size_ratio")
            expected = row["output_bytes"] / row["input_bytes"] if row["input_bytes"] else None
            if (expected is None and ratio is not None) or (
                expected is not None and (not number(ratio) or not math.isclose(ratio, expected, rel_tol=1e-12, abs_tol=1e-12))
            ):
                raise ValueError("Benchmark byte ratio is inconsistent.")
            if row.get("error") is not None:
                raise ValueError("Successful benchmark row cannot contain an error.")
        else:
            if any(row.get(field) is not None for field in ("output_bytes", "encode_ms", "decode_ms", "size_ratio")):
                raise ValueError("Unfinished or failed rows cannot contain measurements.")
            if status == "error":
                if row.get("restored_exactly") is not False or not valid_text(row.get("error")):
                    raise ValueError("Invalid failed benchmark row.")
            elif row.get("restored_exactly") is not None or row.get("error") is not None:
                raise ValueError("Invalid cancelled benchmark row.")
    summary = report.get("summary")
    expected_summary = {
        "total": len(rows), "succeeded": sum(row["status"] == "ok" for row in rows),
        "failed": sum(row["status"] == "error" for row in rows),
        "cancelled": sum(row["status"] == "cancelled" for row in rows),
    }
    if not isinstance(summary, dict) or any(type(summary.get(name)) is not int or summary[name] != value for name, value in expected_summary.items()):
        raise ValueError("Benchmark summary is inconsistent.")
    if bool(summary["cancelled"]) == report["completed"]:
        raise ValueError("Benchmark row statuses conflict with completion flags.")
    return report


def _write_text(text, path, encoding="utf-8"):
    text.encode(encoding)
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding=encoding, newline="") as handle:
        handle.write(text)
    return destination.resolve()


def write_benchmark_json(report, path):
    validate_benchmark_report(report)
    try:
        document = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except (TypeError, ValueError) as error:
        raise ValueError("Benchmark report cannot be serialized.") from error
    return _write_text(document, path)


def _spreadsheet_text(value):
    text = str(value)
    index = 0
    while index < len(text):
        character = text[index]
        if character.isspace() or ord(character) < 32 or ord(character) == 127 or character == "\ufeff":
            index += 1
        else:
            break
    significant = text[index:]
    if significant[:1] in ("=", "+", "-", "@") or (text and ord(text[0]) < 32):
        return "'" + text
    return text


def write_benchmark_csv(report, path):
    validate_benchmark_report(report)
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "recorded_utc", "method", "status", "input_bytes", "output_bytes",
            "encode_median_ms", "decode_median_ms", "output_to_input_ratio",
            "completed_repeats", "requested_repeats", "restored_exactly", "detail",
            "measurement_note",
        ])
        for row in report["rows"]:
            writer.writerow([
                report["created_utc"], row["method"], row["status"], row["input_bytes"],
                "N/A" if row["output_bytes"] is None else row["output_bytes"],
                "N/A" if row["encode_ms"] is None else row["encode_ms"],
                "N/A" if row["decode_ms"] is None else row["decode_ms"],
                "N/A" if row["size_ratio"] is None else row["size_ratio"],
                row["repeats"], report["requested_repeats"],
                "Yes" if row["restored_exactly"] is True else ("No" if row["restored_exactly"] is False else "N/A"),
                _spreadsheet_text(row["detail"]), _spreadsheet_text(report["measurement_note"]),
            ])
    return destination.resolve()


def _xml_text(value):
    text = _safe_detail(value) if any(not character.isprintable() for character in str(value)) else str(value)
    return html.escape(text, quote=True)


def _run_label(report):
    if report["cancelled"]:
        return "Cancelled — partial results"
    if report["time_limit_reached"]:
        return "Time limit reached — partial results"
    return "Completed" if not report["summary"]["failed"] else "Completed with method errors"


def _format_ms(value):
    if value is None:
        return "N/A"
    return "<0.001 ms" if 0 < value < .001 else f"{value:.3f} ms"


def render_benchmark_svg(report, metric="size"):
    """Render measured bars; failed/cancelled rows are labelled, never zero bars."""
    validate_benchmark_report(report)
    definitions = {
        "size": ("Encoded output size", "output_bytes", "UTF-8 bytes"),
        "encode": ("Encoding time", "encode_ms", "median milliseconds"),
        "decode": ("Decoding time", "decode_ms", "median milliseconds"),
    }
    if type(metric) is not str or metric not in definitions:
        raise ValueError("Choose size, encode, or decode as the graph metric.")
    title, field, units = definitions[metric]
    width, height = 960, 218 + 52 * len(report["rows"])
    measured = [row[field] for row in report["rows"] if row["status"] == "ok"]
    scale = max(measured) if measured and max(measured) > 0 else 1
    bar_x, plot_width = 225, 550
    colors = ("#4263eb", "#15803d", "#7c3aed", "#d49b22", "#0891b2", "#c34b60", "#637368")
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="benchmark-title-{metric} benchmark-description-{metric}">',
        f'<title id="benchmark-title-{metric}">{_xml_text(title)}</title>',
        f'<desc id="benchmark-description-{metric}">{_xml_text(MEASUREMENT_NOTE)} {_xml_text(_run_label(report))}</desc>',
        f'<rect width="{width}" height="{height}" rx="14" fill="#f6f8f4"/>',
        '<g font-family="Segoe UI,Arial,sans-serif">',
        f'<text x="28" y="36" fill="#26352d" font-size="22" font-weight="700">{_xml_text(title)}</text>',
        f'<text x="28" y="62" fill="#52685a" font-size="12">{_xml_text(units)} · input {report["input_bytes"]:,} bytes · {report["requested_repeats"]} repeats · warmup excluded</text>',
        f'<text x="28" y="87" fill="#52685a" font-size="12">{_xml_text(_run_label(report))}</text>',
    ]
    if not measured:
        parts.append('<text x="28" y="112" fill="#925d19" font-size="12">No completed measurements. See method status below.</text>')
    for index, row in enumerate(report["rows"]):
        y = 142 + index * 52
        parts.append(f'<text x="28" y="{y + 5}" fill="#26352d" font-size="13">{_xml_text(METHOD_LABELS[row["method"]])}</text>')
        if row["status"] == "ok":
            value = row[field]
            bar_width = value / scale * plot_width
            if bar_width > 0:
                parts.append(f'<rect x="{bar_x}" y="{y - 15}" width="{bar_width:.3f}" height="28" rx="5" fill="{colors[index % len(colors)]}"/>')
            label = f"{value:,} bytes" if metric == "size" else _format_ms(value)
            parts.append(f'<text x="{bar_x + bar_width + 12:.3f}" y="{y + 5}" fill="#26352d" font-size="12">{_xml_text(label)}</text>')
        else:
            label = f"{row['status'].upper()}: {row['detail']}"
            parts.append(f'<text x="{bar_x}" y="{y + 5}" fill="#925d19" font-size="11">{_xml_text(label[:102])}</text>')
    footer_y = height - 52
    parts.extend([
        f'<text x="28" y="{footer_y}" fill="#52685a" font-size="11">Machine-dependent microbenchmark; timings are not a performance guarantee.</text>',
        f'<text x="28" y="{footer_y + 20}" fill="#52685a" font-size="11">Failed or unfinished methods have no measurement. Input text is never executed.</text>',
        "</g></svg>",
    ])
    return "\n".join(parts)


def write_benchmark_svg(report, path, metric="size"):
    return _write_text(render_benchmark_svg(report, metric), path)


def render_benchmark_html(report):
    validate_benchmark_report(report)
    escaped = _xml_text
    rows = []
    for row in report["rows"]:
        size = "N/A" if row["output_bytes"] is None else f"{row['output_bytes']:,}"
        ratio = "N/A" if row["size_ratio"] is None else f"{row['size_ratio']:.3f}×"
        rows.append(
            "<tr>" + "".join(f"<td>{escaped(value)}</td>" for value in (
                METHOD_LABELS[row["method"]], row["status"], size,
                _format_ms(row["encode_ms"]), _format_ms(row["decode_ms"]), ratio,
                f"{row['repeats']}/{report['requested_repeats']}", row["detail"] or "—",
            )) + "</tr>"
        )
    charts = "".join(
        f'<section class="chart">{render_benchmark_svg(report, metric)}</section>'
        for metric in ("size", "encode", "decode")
    )
    summary = report["summary"]
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'none\'; style-src \'unsafe-inline\'; img-src \'none\'; object-src \'none\'; base-uri \'none\'; form-action \'none\'">'
        '<title>PayloadLab performance report</title><style>'
        'body{margin:0;background:#f6f8f4;color:#26352d;font:14px/1.55 "Segoe UI",Arial,sans-serif}'
        'main{max-width:1100px;margin:auto;padding:28px}h1{font-size:28px;margin-bottom:8px}'
        '.note,.panel,.chart{background:#fff;border:1px solid #d7e1d9;border-radius:12px;padding:18px;margin:20px 0}'
        '.note{border-left:5px solid #15803d}.table{overflow:auto}table{width:100%;border-collapse:collapse;font-size:12px}'
        'th,td{text-align:left;padding:10px;border-bottom:1px solid #d7e1d9;vertical-align:top;overflow-wrap:anywhere}th{background:#eaf1e8}'
        'svg{display:block;width:100%;height:auto}.muted{color:#52685a}'
        '@page{size:A4 landscape;margin:12mm}@media print{body{background:#fff}main{padding:0}.chart{break-inside:avoid;padding:0;border:0}.table{overflow:visible}thead{display:table-header-group}tr{break-inside:avoid}}'
        '</style></head><body><main><h1>Performance comparison</h1>'
        f'<p class="muted">Recorded UTC: {escaped(report["created_utc"])} · {escaped(_run_label(report))}</p>'
        f'<div class="note">{escaped(report["measurement_note"])}<br>Empty input has no size ratio. The wall-time budget is checked between operations.</div>'
        f'<p>{summary["succeeded"]}/{summary["total"]} methods measured; {summary["failed"]} errors; {summary["cancelled"]} unfinished. '
        f'Input: {report["input_bytes"]:,} UTF-8 bytes.</p>'
        '<section class="panel table"><table><thead><tr><th>Method</th><th>Status</th><th>Output bytes</th><th>Encode median</th><th>Decode median</th><th>Size ratio</th><th>Repeats</th><th>Detail</th></tr></thead><tbody>'
        + "".join(rows) + "</tbody></table></section>" + charts
        + "</main></body></html>"
    )


def write_benchmark_html(report, path):
    return _write_text(render_benchmark_html(report), path)
