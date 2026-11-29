"""Simulated keyword comparisons and validation of recorded experiments."""

from datetime import datetime, timezone
from .common import (
    check_text,
    text_checksum,
    utc_now,
)
from .config import (
    BUNDLE_FORMAT,
    DEFAULT_KEYWORDS,
    FORMAT_VERSION,
    MAX_INPUT_CHARS,
    MAX_LAYERS,
    MAX_OUTPUT_CHARS,
    MAX_REPORT_VARIANTS,
    METHODS,
    REPORT_FORMAT,
)
from .transforms import (
    restore_bundle,
    transform_text,
)


def normalise_keywords(keywords):
    if keywords is None:
        keywords = DEFAULT_KEYWORDS
    if isinstance(keywords, str):
        keywords = keywords.split(",")
    if not isinstance(keywords, (list, tuple)):
        raise ValueError("Keywords must be a list of strings.")
    cleaned, seen = [], set()
    for keyword in keywords:
        if not isinstance(keyword, str):
            raise ValueError("Each keyword must be text.")
        keyword = keyword.strip()
        folded = keyword.casefold()
        if keyword and folded not in seen:
            cleaned.append(keyword)
            seen.add(folded)
    return cleaned


def scan_keywords(text, keywords):
    check_text(text)
    keywords = normalise_keywords(keywords)
    folded = text.casefold()
    matches = [keyword for keyword in keywords if keyword.casefold() in folded]
    return {"matched": bool(matches), "matches": matches}


def build_report(text, pipelines, key=None, keywords=None, chunk_size=3, noise_count=1):
    check_text(text, MAX_INPUT_CHARS)
    keywords = normalise_keywords(keywords)
    baseline = scan_keywords(text, keywords)
    results = []
    for methods in pipelines:
        bundle = transform_text(text, methods, key, chunk_size, noise_count)
        restored = restore_bundle(bundle, key)
        transformed_scan = scan_keywords(bundle["output"], keywords)
        present = {keyword.casefold() for keyword in transformed_scan["matches"]}
        missing = [keyword for keyword in baseline["matches"] if keyword.casefold() not in present]
        percentage = 100 * len(missing) / len(baseline["matches"]) if baseline["matched"] else None
        results.append({
            "methods": list(methods),
            "output": bundle["output"],
            "output_characters": len(bundle["output"]),
            "round_trip_ok": restored == text,
            "transformed_scan": transformed_scan,
            "restored_scan": scan_keywords(restored, keywords),
            "baseline_keywords_absent": missing,
            "baseline_keywords_absent_percent": percentage,
            "bundle": bundle,
        })
    if not results:
        raise ValueError("At least one experiment is required.")
    no_matches = sum(not result["transformed_scan"]["matched"] for result in results)
    return {
        "format": REPORT_FORMAT,
        "version": FORMAT_VERSION,
        "created_utc": utc_now(),
        "scope": "Case-insensitive literal keyword checks on text; inputs are never executed.",
        "interpretation": (
            "No literal match does not establish an antivirus/EDR bypass. "
            "Restored scans use the known reverse transformations. "
            "Exact text restoration is checked, not runtime behavior."
        ),
        "original": text,
        "original_characters": len(text),
        "keywords": keywords,
        "original_scan": baseline,
        "results": results,
        "summary": {
            "variants_tested": len(results),
            "exact_restorations": sum(result["round_trip_ok"] for result in results),
            "variants_without_literal_matches": no_matches,
            "no_match_variant_percent": 100 * no_matches / len(results) if baseline["matched"] else None,
        },
    }


def comparison_pipelines():
    return [[method] for method in METHODS] + [
        ["rot13", "base64"],
        ["split", "base64"],
        ["xor", "base64"],
        ["insert", "reverse"],
    ]


def validate_report(report):
    """Validate stored report structure and recompute its comparison statistics."""
    if not isinstance(report, dict) or report.get("format") != REPORT_FORMAT:
        raise ValueError("This is not an experiment report.")

    def check_json_data(value, depth=0):
        if depth > 64:
            raise ValueError("Report data is nested too deeply.")
        if isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeEncodeError as error:
                raise ValueError("Report contains invalid Unicode text.") from error
        elif isinstance(value, dict):
            for key, child in value.items():
                if not isinstance(key, str):
                    raise ValueError("Report object keys must be text.")
                check_json_data(key, depth + 1)
                check_json_data(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                check_json_data(child, depth + 1)
        elif type(value) is float:
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError("Report numbers must be finite.")
        elif value is not None and type(value) not in (bool, int):
            raise ValueError("Report contains unsupported data.")

    check_json_data(report)
    if type(report.get("version")) is not int or report["version"] != FORMAT_VERSION:
        raise ValueError("Unsupported report version.")
    original = report.get("original")
    check_text(original, MAX_INPUT_CHARS)
    if type(report.get("original_characters")) is not int or report["original_characters"] != len(original):
        raise ValueError("Report input length is inconsistent.")
    created = report.get("created_utc")
    if not isinstance(created, str):
        raise ValueError("Report creation time is missing.")
    try:
        created_time = datetime.fromisoformat(created)
    except ValueError as error:
        raise ValueError("Invalid report creation time.") from error
    if created_time.tzinfo is None:
        raise ValueError("Report creation time must include its time zone.")
    if created_time.utcoffset().total_seconds() != 0:
        raise ValueError("Report creation time must be in UTC.")
    if not all(isinstance(report.get(field), str) for field in ("scope", "interpretation")):
        raise ValueError("Report descriptions are missing.")
    keywords = report.get("keywords")
    if not isinstance(keywords, list) or normalise_keywords(keywords) != keywords:
        raise ValueError("Report keywords are invalid.")
    baseline = scan_keywords(original, keywords)

    def check_scan(value, expected=None):
        if not isinstance(value, dict) or type(value.get("matched")) is not bool:
            raise ValueError("Invalid keyword scan in report.")
        matches = value.get("matches")
        if not isinstance(matches, list) or not all(isinstance(item, str) for item in matches):
            raise ValueError("Invalid keyword matches in report.")
        if any(item not in keywords for item in matches) or len(matches) != len(set(matches)):
            raise ValueError("Unexpected or duplicate keyword matches.")
        if value["matched"] != bool(matches) or (expected is not None and value != expected):
            raise ValueError("Report keyword results are inconsistent.")

    def check_rate(value, expected):
        if expected is None:
            valid = value is None
        else:
            valid = type(value) in (int, float) and value == expected
        if not valid:
            raise ValueError("Report comparison percentage is inconsistent.")

    check_scan(report.get("original_scan"), baseline)
    results = report.get("results")
    if not isinstance(results, list) or not 1 <= len(results) <= MAX_REPORT_VARIANTS:
        raise ValueError("Report has an invalid result list.")
    checksum = text_checksum(original)
    for result in results:
        if not isinstance(result, dict):
            raise ValueError("Invalid result entry.")
        methods = result.get("methods")
        if not isinstance(methods, list) or not 1 <= len(methods) <= MAX_LAYERS:
            raise ValueError("Invalid method list in report.")
        if any(not isinstance(method, str) or method not in METHODS for method in methods):
            raise ValueError("Unknown report transformation.")
        output = result.get("output")
        check_text(output)
        if type(result.get("output_characters")) is not int or result["output_characters"] != len(output):
            raise ValueError("Report output length is inconsistent.")
        if type(result.get("round_trip_ok")) is not bool:
            raise ValueError("Invalid recorded restoration status.")
        bundle = result.get("bundle")
        if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
            raise ValueError("Invalid bundle inside report.")
        if type(bundle.get("version")) is not int or bundle["version"] != FORMAT_VERSION:
            raise ValueError("Unsupported nested bundle version.")
        layers = bundle.get("layers")
        if not isinstance(layers, list) or len(layers) != len(methods):
            raise ValueError("Report layers do not match its method list.")
        for method, layer in zip(methods, layers):
            if not isinstance(layer, dict) or layer.get("method") != method:
                raise ValueError("Report layer order is inconsistent.")
            metadata = layer.get("metadata")
            if not isinstance(metadata, dict):
                raise ValueError("Invalid layer metadata.")
            if method == "insert":
                stride, length = metadata.get("stride"), metadata.get("source_length")
                if type(stride) is not int or not 2 <= stride <= 11:
                    raise ValueError("Invalid insertion stride.")
                if type(length) is not int or not 0 <= length <= MAX_OUTPUT_CHARS:
                    raise ValueError("Invalid insertion source length.")
        if bundle.get("output") != output or bundle.get("source_sha256") != checksum:
            raise ValueError("Report bundle does not match the recorded data.")
        if type(bundle.get("source_characters")) is not int or bundle["source_characters"] != len(original):
            raise ValueError("Bundle source length does not match the report.")
        if type(bundle.get("xor_key_required")) is not bool or bundle["xor_key_required"] != ("xor" in methods):
            raise ValueError("Bundle key requirement is inconsistent.")
        transformed_scan = scan_keywords(output, keywords)
        check_scan(result.get("transformed_scan"), transformed_scan)
        check_scan(result.get("restored_scan"), baseline if result["round_trip_ok"] else None)
        present = {item.casefold() for item in transformed_scan["matches"]}
        missing = [item for item in baseline["matches"] if item.casefold() not in present]
        if result.get("baseline_keywords_absent") != missing:
            raise ValueError("Report missing-keyword list is inconsistent.")
        rate = 100 * len(missing) / len(baseline["matches"]) if baseline["matched"] else None
        check_rate(result.get("baseline_keywords_absent_percent"), rate)
    summary = report.get("summary")
    if not isinstance(summary, dict):
        raise ValueError("Report summary is missing.")
    no_matches = sum(not result["transformed_scan"]["matched"] for result in results)
    expected_counts = {
        "variants_tested": len(results),
        "exact_restorations": sum(result["round_trip_ok"] for result in results),
        "variants_without_literal_matches": no_matches,
    }
    for field, expected in expected_counts.items():
        if type(summary.get(field)) is not int or summary[field] != expected:
            raise ValueError("Report summary counts are inconsistent.")
    rate = 100 * no_matches / len(results) if baseline["matched"] else None
    check_rate(summary.get("no_match_variant_percent"), rate)
    return report
