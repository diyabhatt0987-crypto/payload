"""Compare only the fixed, allowlisted teaching demos before and after restoration."""

import html
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from types import MappingProxyType

from .common import text_checksum, utc_now
from .config import MAX_LAYERS, METHODS
from .transforms import restore_bundle, transform_text, validate_bundle


BEHAVIOR_REPORT_FORMAT = "text-transform-fixed-demo-behavior"
BEHAVIOR_REPORT_VERSION = 1
BEHAVIOR_DEMOS = MappingProxyType({
    "greeting": MappingProxyType({
        "label": "Friendly greeting",
        "source": 'print("Hello from PayloadLab!")\nprint("This is a harmless built-in demo.")\n',
    }),
    "arithmetic": MappingProxyType({
        "label": "Simple arithmetic",
        "source": (
            "values = (1, 2, 3, 4, 5)\n"
            'print("Total:", sum(values))\n'
            'print("Count:", len(values))\n'
            'print("Average:", sum(values) // len(values))\n'
        ),
    }),
    "unicode": MappingProxyType({
        "label": "Hindi and emoji",
        "source": 'print("नमस्ते 🌸")\nprint("Unicode text restored correctly.")\n',
    }),
})


def behavior_demo_options():
    """Return only the fixed built-in examples offered by the interface."""
    return [(demo_id, demo["label"]) for demo_id, demo in BEHAVIOR_DEMOS.items()]


def _approved_behavior_demo(demo_id):
    if type(demo_id) is not str or demo_id not in BEHAVIOR_DEMOS:
        raise ValueError("Choose one of the fixed built-in demo examples.")
    return BEHAVIOR_DEMOS[demo_id]


def _run_approved_behavior_demo(demo_id, source):
    """Private runner: exact approved source is the execution gate, not cwd."""
    approved = _approved_behavior_demo(demo_id)
    if type(source) is not str or source != approved["source"]:
        raise ValueError("Only the exact fixed built-in demo source can be run.")
    executable = str(Path(sys.executable).resolve())
    if not Path(executable).is_file():
        raise ValueError("The current Python interpreter could not be found.")

    def timeout_text(value):
        if value is None:
            return ""
        return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value

    with tempfile.TemporaryDirectory(prefix="payloadlab-fixed-demo-") as folder:
        environment = {"TEMP": folder, "TMP": folder}
        for name in ("SystemRoot", "WINDIR"):
            if os.environ.get(name):
                environment[name] = os.environ[name]
        try:
            completed = subprocess.run(
                [executable, "-I", "-S", "-B", "-X", "utf8", "-c", source],
                shell=False, cwd=folder, env=environment,
                stdin=subprocess.DEVNULL, capture_output=True,
                text=True, encoding="utf-8", errors="strict", timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {
                "stdout": completed.stdout,
                "stderr": completed.stderr,
                "returncode": completed.returncode,
                "timed_out": False,
            }
        except subprocess.TimeoutExpired as error:
            return {
                "stdout": timeout_text(error.stdout),
                "stderr": timeout_text(error.stderr),
                "returncode": None,
                "timed_out": True,
            }


def _behavior_observations(original_run, restored_run):
    completed = not original_run["timed_out"] and not restored_run["timed_out"]
    stdout_equal = original_run["stdout"] == restored_run["stdout"]
    stderr_equal = original_run["stderr"] == restored_run["stderr"]
    returncode_equal = completed and original_run["returncode"] == restored_run["returncode"]
    return {
        "source_restored_exactly": True,
        "stdout_equal": stdout_equal,
        "stderr_equal": stderr_equal,
        "returncode_equal": returncode_equal,
        "both_completed": completed,
        "both_succeeded": completed and original_run["returncode"] == restored_run["returncode"] == 0,
        "observed_outputs_equal": completed and stdout_equal and stderr_equal and returncode_equal,
    }


def compare_demo_behavior(demo_id, methods, key=None, chunk_size=3, noise_count=1):
    """Transform and restore a fixed example, then compare its console results.

    Neither arbitrary input text nor user-supplied script files are accepted.
    The restored source must equal the approved constant before either run.
    """
    demo = _approved_behavior_demo(demo_id)
    source = demo["source"]
    bundle = transform_text(source, methods, key, chunk_size, noise_count)
    restored = restore_bundle(bundle, key)
    if type(restored) is not str or restored != source:
        raise ValueError("The restored demo does not match its approved source; nothing was run.")
    original_run = _run_approved_behavior_demo(demo_id, source)
    restored_run = _run_approved_behavior_demo(demo_id, restored)
    report = {
        "format": BEHAVIOR_REPORT_FORMAT,
        "version": BEHAVIOR_REPORT_VERSION,
        "created_utc": utc_now(),
        "scope": (
            "Only fixed built-in harmless examples are run. The comparison covers "
            "stdout, stderr and exit status, not general runtime equivalence."
        ),
        "demo_id": demo_id,
        "demo_label": demo["label"],
        "source": source,
        "restored_source": restored,
        "methods": list(methods),
        "bundle": bundle,
        "original_run": original_run,
        "restored_run": restored_run,
        "summary": _behavior_observations(original_run, restored_run),
    }
    validate_behavior_report(report)
    return report


def validate_behavior_report(report):
    """Check a recorded comparison without running either stored source."""
    if not isinstance(report, dict) or report.get("format") != BEHAVIOR_REPORT_FORMAT:
        raise ValueError("This is not a fixed-demo behavior report.")
    if type(report.get("version")) is not int or report["version"] != BEHAVIOR_REPORT_VERSION:
        raise ValueError("Unsupported fixed-demo behavior report version.")
    demo = _approved_behavior_demo(report.get("demo_id"))
    if report.get("demo_label") != demo["label"]:
        raise ValueError("The demo label does not match the selected example.")
    if type(report.get("source")) is not str or report["source"] != demo["source"]:
        raise ValueError("The report source is not an approved built-in example.")
    if type(report.get("restored_source")) is not str or report["restored_source"] != demo["source"]:
        raise ValueError("The report does not contain the exact restored demo source.")
    for field in ("created_utc", "scope"):
        value = report.get(field)
        if not isinstance(value, str) or not value or len(value) > 2000:
            raise ValueError(f"Invalid behavior report field: {field}")
        value.encode("utf-8")
    try:
        timestamp = datetime.fromisoformat(report["created_utc"])
        if timestamp.tzinfo is None or timestamp.utcoffset().total_seconds() != 0:
            raise ValueError("Creation time must include the UTC time zone.")
    except (ValueError, OverflowError) as error:
        raise ValueError("Behavior report creation time must be a valid UTC timestamp.") from error
    methods = report.get("methods")
    if not isinstance(methods, list) or not 1 <= len(methods) <= MAX_LAYERS:
        raise ValueError("Invalid demo transformation list.")
    if any(type(method) is not str or method not in METHODS for method in methods):
        raise ValueError("Unknown demo transformation.")
    bundle = validate_bundle(report.get("bundle"))
    if methods != [layer["method"] for layer in bundle["layers"]]:
        raise ValueError("The demo bundle layer order is inconsistent.")
    if bundle["source_characters"] != len(demo["source"]) or bundle["source_sha256"] != text_checksum(demo["source"]):
        raise ValueError("The demo bundle does not match its approved source.")
    for field in ("original_run", "restored_run"):
        run = report.get(field)
        if not isinstance(run, dict) or type(run.get("timed_out")) is not bool:
            raise ValueError("Invalid recorded demo run.")
        for stream in ("stdout", "stderr"):
            value = run.get(stream)
            if not isinstance(value, str) or len(value) > 100_000:
                raise ValueError("Invalid recorded demo output.")
            value.encode("utf-8")
        if run["timed_out"]:
            if run.get("returncode") is not None:
                raise ValueError("A timed-out demo cannot have a recorded exit code.")
        elif type(run.get("returncode")) is not int:
            raise ValueError("A completed demo must have a recorded integer exit code.")
    expected = _behavior_observations(report["original_run"], report["restored_run"])
    summary = report.get("summary")
    if not isinstance(summary, dict) or any(type(summary.get(name)) is not bool for name in expected):
        raise ValueError("Invalid behavior comparison summary.")
    if summary != expected:
        raise ValueError("The behavior summary does not match its recorded console results.")
    return report


def render_behavior_html(report):
    """Build a static, escaped report; opening/exporting it never reruns code."""
    validate_behavior_report(report)

    def escaped(value):
        return html.escape(str(value), quote=True)

    def yes_no(value):
        return "Yes" if value else "No"

    summary = report["summary"]
    style = """
    :root { color-scheme: light; font-family: "Segoe UI", Arial, sans-serif; color: #243247; background: #f3f6fc; }
    * { box-sizing: border-box; }
    body { margin: 0; line-height: 1.55; }
    main { max-width: 1040px; margin: auto; padding: 32px 24px 48px; }
    h1 { margin: 8px 0; font-size: 30px; } h2 { margin: 0 0 14px; font-size: 20px; }
    .eyebrow { color: #2563eb; font-size: 12px; font-weight: 700; letter-spacing: .08em; }
    .muted { color: #52677d; }
    .panel { margin-top: 22px; padding: 22px; background: white; border: 1px solid #dbe3ef; border-radius: 12px; }
    .note { background: #eaf1ff; border-left: 4px solid #2563eb; padding: 16px 20px; margin-top: 22px; }
    .metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin-top: 22px; }
    .metric { background: white; padding: 18px; border: 1px solid #dbe3ef; border-radius: 10px; }
    .metric strong { display: block; color: #0f766e; font-size: 26px; }
    .table-wrap { overflow-x: auto; } table { width: 100%; border-collapse: collapse; }
    th, td { text-align: left; vertical-align: top; padding: 11px; border-bottom: 1px solid #dbe3ef; overflow-wrap: anywhere; }
    thead th { background: #eaf1ff; } pre { white-space: pre-wrap; overflow-wrap: anywhere; margin: 0; }
    pre code { font: 13px/1.55 Consolas, monospace; }
    .code { background: #f7f9fd; border: 1px solid #dbe3ef; padding: 15px; border-radius: 7px; }
    .meta { overflow-wrap: anywhere; }
    @page { size: A4; margin: 14mm; }
    @media print { :root { background: white; } main { padding: 0; } .panel, .metric { border-radius: 0; } h1,h2 { break-after: avoid; } thead { display: table-header-group; } tr { break-inside: avoid; } }
    """
    rows = []
    for label, field in (("Standard output", "stdout"), ("Error output", "stderr"), ("Exit code", "returncode"), ("Timed out", "timed_out")):
        values = []
        for run_field in ("original_run", "restored_run"):
            value = report[run_field][field]
            if field == "timed_out":
                value = yes_no(value)
            elif value is None:
                value = "No exit code (timed out)"
            elif value == "" and field in ("stdout", "stderr"):
                value = "(empty)"
            values.append(f"<td><pre><code>{escaped(value)}</code></pre></td>")
        rows.append(f"<tr><th scope=\"row\">{escaped(label)}</th>{''.join(values)}</tr>")
    cards = [
        ("Source restored exactly", summary["source_restored_exactly"]),
        ("Console results match", summary["observed_outputs_equal"]),
        ("Both runs completed", summary["both_completed"]),
        ("Both exited successfully", summary["both_succeeded"]),
    ]
    metrics = "".join(
        f'<div class="metric"><strong>{yes_no(value)}</strong>{escaped(label)}</div>'
        for label, value in cards
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; img-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><title>Fixed Demo Output Comparison</title>
<style>{style}</style></head><body><main>
<header><div class="eyebrow">PAYLOADLAB · FIXED HARMLESS EXAMPLES</div>
<h1>Demo output comparison</h1><p class="muted">{escaped(report["demo_label"])} · Recorded {escaped(report["created_utc"])}</p></header>
<div class="note">Only the selected built-in example was run. This compares stdout, stderr and exit status.
Matching results do not prove general runtime equivalence. Exporting or opening this saved report does not run code.</div>
<section class="metrics" aria-label="Recorded comparison results">{metrics}</section>
<section class="panel"><h2>Recorded console results</h2><div class="table-wrap"><table>
<thead><tr><th scope="col">Observation</th><th scope="col">Original example</th><th scope="col">Restored example</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div></section>
<section class="panel"><h2>Transformations</h2><p class="meta">{escaped(" → ".join(report["methods"]))}</p>
<p>Source SHA-256: <span class="meta">{escaped(report["bundle"]["source_sha256"])}</span></p>
<div class="code"><pre><code>{escaped(report["bundle"]["output"])}</code></pre></div></section>
<section class="panel"><h2>Approved example source</h2>
<div class="code"><pre><code>{escaped(report["source"])}</code></pre></div></section>
</main></body></html>
"""


def write_behavior_html(report, path):
    document = render_behavior_html(report)
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(document)
    return destination.resolve()
