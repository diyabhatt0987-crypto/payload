"""Built-in correctness checks for transformations and reports."""

from pathlib import Path
import csv
import json
import tempfile
from .behavior_demo import (
    _run_approved_behavior_demo,
    compare_demo_behavior,
)
from .binary_tools import (
    encode_binary,
    encode_binary_file,
    read_binary_bundle,
    read_binary_file,
    restore_binary_bundle,
    validate_binary_bundle,
    write_binary_output,
)
from .common import (
    utc_now,
)
from .config import (
    FORMAT_VERSION,
    METHODS,
    SAMPLE_TEXT,
)
from .diagrams import (
    render_diagram_svg,
    write_diagram_html,
    write_diagram_svg,
)
from .experiments import (
    build_report,
    comparison_pipelines,
    normalise_keywords,
    validate_report,
)
from .reporting import (
    render_html_report,
    write_csv_report,
)
from .screenshots import (
    MAX_SCREENSHOT_PIXELS,
    _png_from_rgb,
)
from .storage import (
    load_latest_experiment,
    read_bundle_file,
    save_history,
    write_json,
    write_text_output,
)
from .transforms import (
    decode_base64,
    decode_xor,
    encode_base64,
    encode_xor,
    restore_bundle,
    reverse_layer,
    rot13_transform,
    transform_text,
)


def run_self_tests():
    """Run deterministic checks and isolated file tests without changing user state."""
    checks = []

    def run(name, action):
        try:
            passed = action() is True
            detail = "" if passed else "The result did not match the expected behavior."
        except Exception as error:
            passed = False
            detail = f"{type(error).__name__}: {error}"
        checks.append({"name": name, "passed": passed, "detail": detail})

    def rejected(action, exception_type=ValueError):
        try:
            action()
        except exception_type:
            return True
        return False

    unicode_text = "  \u0928\u092e\u0938\u094d\u0924\u0947 \U0001f338\r\n\\x41\x00\n  "
    run("Base64 known output", lambda: encode_base64("Diya") == "RGl5YQ==")
    run("Base64 known decoding", lambda: decode_base64("ZGl5YQ==") == "diya")
    run("Base64 Hindi and emoji", lambda: encode_base64("\u0928\u092e\u0938\u094d\u0924\u0947 \U0001f338") == "4KSo4KSu4KS44KWN4KSk4KWHIPCfjLg=")
    run("ROT13 known output", lambda: rot13_transform("Hello123") == "Uryyb123")
    run("ROT13 leaves Hindi unchanged", lambda: rot13_transform(" \u0928\u092e\u0938\u094d\u0924\u0947 \U0001f338 123 ") == " \u0928\u092e\u0938\u094d\u0924\u0947 \U0001f338 123 ")
    run("XOR known output", lambda: encode_xor("Hi", "K") == "0322")
    run("XOR known decoding", lambda: decode_xor("030e070704", "k") == "hello")
    run("Reject empty XOR key", lambda: rejected(lambda: encode_xor("hello", "")))
    run("Reject invalid Base64", lambda: rejected(lambda: decode_base64("!!!!")))
    run("Reject non-UTF-8 Base64 data", lambda: rejected(lambda: decode_base64("/w==")))
    run("Reject invalid XOR hex", lambda: rejected(lambda: decode_xor("0g", "K")))
    run("Reject invalid byte escapes", lambda: rejected(lambda: reverse_layer(r"\xZZ", "escape")))
    run("Reject non-string split chunks", lambda: rejected(lambda: reverse_layer('["ok",3]', "split")))

    for method in METHODS:
        run(
            f"Unicode, spaces and newlines: {method}",
            lambda method=method: restore_bundle(
                transform_text(unicode_text, [method], "lab-key"), "lab-key"
            ) == unicode_text,
        )
    for method in METHODS:
        run(
            f"Empty input: {method}",
            lambda method=method: restore_bundle(transform_text("", [method], "K"), "K") == "",
        )
    run(
        "Mixed layers restore in reverse order",
        lambda: restore_bundle(
            transform_text(unicode_text, ["insert", "split", "escape", "xor", "base64", "reverse"], "K"), "K"
        ) == unicode_text,
    )
    run(
        "Repeated layers restore exactly",
        lambda: restore_bundle(
            transform_text(unicode_text, ["xor", "xor", "base64", "base64"], "K"), "K"
        ) == unicode_text,
    )
    run(
        "Unicode XOR key",
        lambda: decode_xor(encode_xor(unicode_text, "\u0915\u0941\u0902\u091c\u0940\U0001f511"), "\u0915\u0941\u0902\u091c\u0940\U0001f511") == unicode_text,
    )
    def wrong_key_check():
        bundle = transform_text("hello", ["xor"], "K")
        return rejected(lambda: restore_bundle(bundle, "L"))

    run("Bundle detects a wrong XOR key", wrong_key_check)
    run(
        "Bundle JSON round trip",
        lambda: restore_bundle(
            json.loads(json.dumps(transform_text(unicode_text, ["insert", "base64"]))),
        ) == unicode_text,
    )
    run("XOR key is not stored in bundle", lambda: "SELF_TEST_SECRET_KEY" not in json.dumps(
        transform_text("lab text", ["xor"], "SELF_TEST_SECRET_KEY")
    ))

    def invalid_bundle():
        bundle = transform_text("hello", ["base64"])
        bundle["version"] = True
        return rejected(lambda: restore_bundle(bundle))

    run("Reject invalid bundle version", invalid_bundle)
    def sample_report():
        return build_report(SAMPLE_TEXT, comparison_pipelines(), "lab-key")

    def comparison_check():
        report = sample_report()
        return report["summary"]["variants_tested"] == 11 and report["summary"]["exact_restorations"] == 11

    def report_schema_check():
        report = sample_report()
        return validate_report(report) is report

    def restored_scan_check():
        report = sample_report()
        return all(result["restored_scan"] == report["original_scan"] for result in report["results"])

    run("Every sample comparison restores exactly", comparison_check)
    run("Report schema and statistics", report_schema_check)
    run("Restored keyword checks match original", restored_scan_check)
    run(
        "No baseline matches produces N/A rate",
        lambda: build_report("ordinary text", [["base64"]], keywords=["LAB_MARKER"])["summary"]["no_match_variant_percent"] is None,
    )
    run(
        "Keyword deduplication ignores case",
        lambda: normalise_keywords(["", "hello", "HELLO", " token "]) == ["hello", "token"],
    )

    def malformed_report():
        damaged = json.loads(json.dumps(sample_report()))
        damaged["summary"]["variants_tested"] = 0
        return rejected(lambda: validate_report(damaged))

    def malformed_unicode():
        damaged = json.loads(json.dumps(sample_report()))
        damaged["results"][0]["output"] = "\ud800"
        damaged["results"][0]["output_characters"] = 1
        damaged["results"][0]["bundle"]["output"] = "\ud800"
        return rejected(lambda: validate_report(damaged))

    run("Reject inconsistent report statistics", malformed_report)
    run("Reject invalid Unicode in stored reports", malformed_unicode)

    def file_round_trip():
        with tempfile.TemporaryDirectory(prefix="paymain-selftest-") as folder:
            path = Path(folder) / "bundle.json"
            bundle = transform_text(unicode_text, ["insert", "xor"], "K")
            write_json(bundle, path)
            return restore_bundle(read_bundle_file(path), "K") == unicode_text

    def exact_text_export():
        with tempfile.TemporaryDirectory(prefix="paymain-selftest-") as folder:
            path = Path(folder) / "output.txt"
            write_text_output(unicode_text, path)
            return (
                path.read_bytes() == unicode_text.encode("utf-8")
                and rejected(lambda: write_text_output("replacement", path), FileExistsError)
                and path.read_bytes() == unicode_text.encode("utf-8")
            )

    def history_recovery():
        report = sample_report()
        with tempfile.TemporaryDirectory(prefix="paymain-selftest-") as folder:
            path = save_history(report, folder)
            (Path(folder) / "experiment_99999999_broken.json").write_text("{broken", encoding="utf-8")
            loaded, selected = load_latest_experiment(folder)
            return loaded == report and selected == path

    def html_escaping():
        sample = build_report("<script>lab</script>", [["reverse"]], keywords=["lab"])
        document = render_html_report(sample)
        return "<script>" not in document and "&lt;script&gt;lab&lt;/script&gt;" in document

    def csv_export():
        report = sample_report()
        with tempfile.TemporaryDirectory(prefix="paymain-selftest-") as folder:
            path = Path(folder) / "comparison.csv"
            write_csv_report(report, path)
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            return len(rows) == len(report["results"]) + 1 and all(len(row) == len(rows[0]) for row in rows)

    run("Saved bundle file restores correctly", file_round_trip)
    run("Text export preserves bytes and refuses overwrite", exact_text_export)
    run("History recovers from an incomplete latest file", history_recovery)
    run("HTML escapes source markup", html_escaping)
    run("CSV contains one row per variant", csv_export)

    all_bytes = bytes(range(256))
    for method in ("base64", "xor"):
        run(
            f"Binary all 256 byte values: {method}",
            lambda method=method: restore_binary_bundle(
                encode_binary(all_bytes, method, "\u0915\u0941\u0902\u091c\u0940"), "\u0915\u0941\u0902\u091c\u0940"
            ) == all_bytes,
        )
        run(
            f"Binary empty input: {method}",
            lambda method=method: restore_binary_bundle(encode_binary(b"", method, "K"), "K") == b"",
        )

    def binary_wrong_key():
        bundle = encode_binary(all_bytes, "xor", "lab-key")
        return rejected(lambda: restore_binary_bundle(bundle, "wrong-key"))

    def binary_wrong_hash():
        bundle = encode_binary(all_bytes, "base64")
        bundle["source_sha256"] = "0" * 64
        return rejected(lambda: restore_binary_bundle(bundle))

    def binary_wrong_version():
        bundle = encode_binary(all_bytes, "base64")
        return all(
            rejected(lambda version=version: restore_binary_bundle(dict(bundle, version=version)))
            for version in (True, 2)
        )

    def binary_noncanonical_base64():
        bundle = encode_binary(b"\x00", "base64")
        bundle["output"] = "AB=="
        return rejected(lambda: validate_binary_bundle(bundle))

    def binary_file_round_trip():
        with tempfile.TemporaryDirectory(prefix="paymain-selftest-") as folder:
            source = Path(folder) / "original.bin"
            encoded = Path(folder) / "bundle.json"
            restored = Path(folder) / "restored.bin"
            source.write_bytes(all_bytes)
            write_json(encode_binary_file(source, "xor", "K"), encoded)
            data = restore_binary_bundle(read_binary_bundle(encoded), "K")
            write_binary_output(data, restored)
            return (
                read_binary_file(source) == all_bytes
                and restored.read_bytes() == all_bytes
                and rejected(lambda: write_binary_output(b"replacement", restored), FileExistsError)
                and restored.read_bytes() == all_bytes
            )

    run("Binary checksum detects the wrong key", binary_wrong_key)
    run("Binary checksum detects a changed source hash", binary_wrong_hash)
    run("Reject invalid binary bundle versions", binary_wrong_version)
    run("Reject noncanonical binary Base64", binary_noncanonical_base64)
    run("Binary files restore exact bytes without overwrite", binary_file_round_trip)
    run("Reject an integer as binary data", lambda: rejected(lambda: encode_binary(256, "base64")))
    run("Reject an empty binary XOR key", lambda: rejected(lambda: encode_binary(all_bytes, "xor", "")))

    def fixed_demo_check(demo_id, methods, expected_output):
        report = compare_demo_behavior(demo_id, methods, "lab-key")
        return (
            report["summary"]["observed_outputs_equal"] is True
            and report["summary"]["both_succeeded"] is True
            and report["source"] == report["restored_source"]
            and expected_output in report["original_run"]["stdout"]
            and report["original_run"]["stderr"] == report["restored_run"]["stderr"] == ""
        )

    run(
        "Fixed greeting demo preserves console output",
        lambda: fixed_demo_check("greeting", ["base64"], "Hello from PayloadLab!"),
    )
    run(
        "Fixed arithmetic demo preserves console output",
        lambda: fixed_demo_check("arithmetic", ["xor", "base64"], "Total: 15"),
    )
    run(
        "Fixed Unicode demo preserves Hindi and emoji",
        lambda: fixed_demo_check("unicode", ["escape", "rot13"], "\u0928\u092e\u0938\u094d\u0924\u0947 \U0001f338"),
    )
    run(
        "Reject unknown demos and unapproved source text",
        lambda: (
            rejected(lambda: compare_demo_behavior("not-a-demo", ["base64"]))
            and rejected(lambda: _run_approved_behavior_demo("greeting", 'print("Unapproved self-test example")\n'))
        ),
    )

    def diagram_xml_check(kind, expected_ids):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(render_diagram_svg(kind))
        ids = {element.get("id") for element in root.iter()}
        view_box = root.get("viewBox", "").split()
        return (
            root.tag == "{http://www.w3.org/2000/svg}svg"
            and len(view_box) == 4 and float(view_box[2]) > 0 and float(view_box[3]) > 0
            and expected_ids.issubset(ids)
            and not root.findall(".//{http://www.w3.org/2000/svg}script")
        )

    def diagram_file_export():
        with tempfile.TemporaryDirectory(prefix="paymain-selftest-") as folder:
            svg_path = Path(folder) / "workflow.svg"
            html_path = Path(folder) / "architecture.html"
            write_diagram_svg("workflow", svg_path)
            write_diagram_html("architecture", html_path)
            before = svg_path.read_bytes()
            document = html_path.read_text(encoding="utf-8")
            return (
                svg_path.read_text(encoding="utf-8") == render_diagram_svg("workflow")
                and "<svg " in document and "<script" not in document.lower()
                and rejected(lambda: write_diagram_svg("workflow", svg_path), FileExistsError)
                and svg_path.read_bytes() == before
                and rejected(lambda: render_diagram_svg("unknown"))
            )

    run(
        "Workflow SVG is valid XML with all six stages",
        lambda: diagram_xml_check(
            "workflow", {"node-input", "node-transform", "node-detect", "node-verify", "node-report", "node-save"}
        ),
    )
    run(
        "Architecture SVG is valid XML with its modules",
        lambda: diagram_xml_check(
            "architecture", {"node-frontends", "node-core", "node-detector", "node-verifier", "node-reports", "node-binary", "node-demo"}
        ),
    )
    run("Diagram exports are static, whitelisted and do not overwrite", diagram_file_export)

    def png_structure():
        import struct
        import zlib
        pixels = b"\xff\x00\x00\x00\xff\x00\x00\x00\xff\xff\xff\x00"
        document = _png_from_rgb(2, 2, pixels)
        if document[:8] != b"\x89PNG\r\n\x1a\n":
            return False
        cursor, chunks = 8, []
        while cursor + 12 <= len(document):
            length = int.from_bytes(document[cursor:cursor + 4], "big")
            kind = document[cursor + 4:cursor + 8]
            end = cursor + 12 + length
            if end > len(document):
                return False
            data = document[cursor + 8:cursor + 8 + length]
            checksum = int.from_bytes(document[cursor + 8 + length:end], "big")
            if checksum != zlib.crc32(kind + data) & 0xffffffff:
                return False
            chunks.append((kind, data, checksum))
            cursor = end
        return (
            cursor == len(document)
            and [kind for kind, _, _ in chunks] == [b"IHDR", b"IDAT", b"IEND"]
            and struct.unpack(">IIBBBBB", chunks[0][1]) == (2, 2, 8, 2, 0, 0, 0)
            and zlib.decompress(chunks[1][1]) == b"\x00" + pixels[:6] + b"\x00" + pixels[6:]
            and chunks[2][1] == b"" and chunks[2][2] == 0xae426082
        )

    run("Pure PNG encoder produces valid RGB chunks and pixels", png_structure)
    run(
        "Pure PNG encoder rejects invalid dimensions and pixel lengths",
        lambda: (
            rejected(lambda: _png_from_rgb(0, 1, b""))
            and rejected(lambda: _png_from_rgb(True, 1, b"\x00\x00\x00"))
            and rejected(lambda: _png_from_rgb(2, 2, b"\x00"))
            and rejected(lambda: _png_from_rgb(MAX_SCREENSHOT_PIXELS + 1, 1, b""))
        ),
    )
    passed = sum(check["passed"] for check in checks)
    return {
        "format": "text-transform-self-test",
        "version": FORMAT_VERSION,
        "created_utc": utc_now(),
        "checks": checks,
        "summary": {"total": len(checks), "passed": passed, "failed": len(checks) - passed},
        "all_passed": passed == len(checks),
    }
