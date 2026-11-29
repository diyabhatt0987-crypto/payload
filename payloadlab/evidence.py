"""Fixed harmless demo fixtures and reproducible screenshot packs."""

from datetime import datetime, timezone
from pathlib import Path
import hashlib
import os
import subprocess
import sys
from . import config
from .behavior_demo import (
    compare_demo_behavior,
    write_behavior_html,
)
from .binary_tools import (
    encode_binary,
    read_binary_bundle,
    read_binary_file,
    restore_binary_bundle,
    write_binary_output,
)
from .common import (
    utc_now,
)
from .config import (
    DEFAULT_KEYWORDS,
    PROJECT_DIR,
    SAMPLE_TEXT,
)
from .diagrams import (
    write_diagram_html,
    write_diagram_svg,
)
from .executable_strings import (
    inspect_executable_file,
    write_strings_csv,
    write_strings_text,
)
from .experiments import (
    build_report,
    comparison_pipelines,
)
from .reporting import (
    write_csv_report,
    write_html_report,
)
from .selfchecks import (
    run_self_tests,
)
from .storage import (
    write_json,
    write_text_output,
)
from .transforms import (
    restore_bundle,
)
from .yara_scan import (
    SAMPLE_YARA_RULE,
    scan_yara_file,
    yara_status,
)


EVIDENCE_SCREENS = (
    "01_base64", "02_xor_unicode", "03_layers", "04_keyword_comparison",
    "05_saved_bundle_restore", "06_binary_bytes", "07_fixed_behavior",
    "08_self_tests", "09_workflow", "10_architecture",
    "11_executable_strings", "12_yara_static",
)


def create_evidence_directory(parent=None):
    parent = Path(parent).expanduser() if parent is not None else config.REPORTS_DIR / "evidence"
    parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    destination = parent / f"demo_{stamp}"
    destination.mkdir()
    return destination.resolve()


def prepare_demo_evidence(directory):
    """Write fixed fixtures and verified results without touching user history."""
    folder = Path(directory)
    for name, text, methods, key in (
        ("base64_demo", "Diya", ["base64"], None),
        ("xor_demo", "नमस्ते 🌸", ["xor"], "lab-key"),
        ("layered_demo", SAMPLE_TEXT, ["rot13", "base64"], None),
    ):
        report = build_report(text, [methods], key=key, keywords=[])
        if not report["results"][0]["round_trip_ok"]:
            raise ValueError("A fixed text fixture did not restore exactly.")
        write_json(report, folder / f"{name}.json")
    bundle = report["results"][0]["bundle"]
    write_json(bundle, folder / "layered_bundle.json")
    write_text_output(restore_bundle(bundle), folder / "restored_text.txt")
    write_text_output(SAMPLE_TEXT, folder / "sample_text.txt")
    comparison = build_report(SAMPLE_TEXT, comparison_pipelines(), "lab-key", DEFAULT_KEYWORDS)
    write_json(comparison, folder / "comparison.json")
    write_html_report(comparison, folder / "comparison.html")
    write_csv_report(comparison, folder / "comparison.csv")
    tests = run_self_tests()
    if not tests["all_passed"]:
        raise ValueError("A toolkit self-test failed; demo evidence was not completed.")
    write_json(tests, folder / "self_tests.json")
    raw = bytes(range(256))
    write_binary_output(raw, folder / "sample_all_bytes.bin")
    binary_bundle = encode_binary(raw, "base64", source_name="sample_all_bytes.bin")
    write_json(binary_bundle, folder / "binary_bundle.json")
    restored = restore_binary_bundle(read_binary_bundle(folder / "binary_bundle.json"))
    write_binary_output(restored, folder / "restored_bytes.bin")
    if read_binary_file(folder / "restored_bytes.bin") != raw:
        raise ValueError("Saved binary fixture differs from its original bytes.")
    behavior = compare_demo_behavior("unicode", ["insert", "base64"])
    if not behavior["summary"]["both_succeeded"] or not behavior["summary"]["observed_outputs_equal"]:
        raise ValueError("The fixed demo outputs did not match.")
    write_json(behavior, folder / "behavior.json")
    write_behavior_html(behavior, folder / "behavior.html")
    for kind in ("workflow", "architecture"):
        write_diagram_svg(kind, folder / f"{kind}.svg")
        write_diagram_html(kind, folder / f"{kind}.html")
    strings = inspect_executable_file(sys.executable, min_length=6, encodings=["ascii"])
    write_json(strings, folder / "executable_strings.json")
    write_strings_text(strings, folder / "executable_strings.txt")
    write_strings_csv(strings, folder / "executable_strings.csv")
    write_text_output(SAMPLE_YARA_RULE, folder / "sample_rules.yar")
    engine_status = yara_status()
    write_json(engine_status, folder / "yara_engine.json")
    if engine_status["available"]:
        scan = scan_yara_file(folder / "sample_text.txt", SAMPLE_YARA_RULE)
        write_json(scan, folder / "yara_scan.json")
    return {"self_tests": tests["summary"], "comparison": comparison["summary"],
            "binary_restored_exactly": True, "fixed_demo_outputs_match": True,
            "executable_strings": strings["total_strings"], "yara_engine": engine_status}


def launch_demo_evidence(parent=None):
    """Capture fixed examples in isolated short-lived application windows."""
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        raise ValueError("Demo screenshots require a Windows or X11 desktop.")
    gui_script = PROJECT_DIR / "gui.py"
    if not gui_script.is_file():
        raise ValueError("Keep gui.py next to paymain.py to generate screenshots.")
    destination = create_evidence_directory(parent)
    summary = prepare_demo_evidence(destination)
    for name in EVIDENCE_SCREENS:
        screenshot = destination / f"{name}.png"
        for attempt in range(3):
            try:
                result = subprocess.run(
                    [sys.executable, "-X", "utf8", str(gui_script), "--capture-screen", name,
                     "--evidence-folder", str(destination)],
                    cwd=PROJECT_DIR, capture_output=True, text=True, encoding="utf-8",
                    timeout=15, shell=False,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                data = screenshot.read_bytes() if screenshot.is_file() else b""
                if result.returncode == 0 and data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(bytes.fromhex("0000000049454e44ae426082")):
                    break
                detail = result.stderr.strip()[-800:] or "The demo window closed before capture completed."
            except subprocess.TimeoutExpired:
                detail = "The screenshot window timed out."
            if screenshot.is_file():
                screenshot.unlink()  # Only a partial image in this new evidence folder.
            if attempt == 2:
                raise ValueError(f"Could not capture {name}: {detail} Partial evidence remains in {destination}.")
    files = [
        {"file": path.name, "bytes": path.stat().st_size,
         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in sorted(destination.iterdir()) if path.is_file()
    ]
    manifest = {"format": "payloadlab-demo-evidence", "version": 1,
                "created_utc": utc_now(), "complete": True,
                "screenshots": [f"{name}.png" for name in EVIDENCE_SCREENS],
                "files": files, **summary,
                "scope": "Fixed harmless examples; literal keyword checks are not antivirus or EDR results."}
    manifest_path = write_json(manifest, destination / "manifest.json")
    return {"directory": destination, "manifest": manifest, "manifest_path": manifest_path}
