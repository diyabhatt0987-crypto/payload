"""Optional bounded static YARA scans isolated in the toolkit's worker process."""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import config
from .common import positive_integer, utc_now
from .config import SAMPLE_TEXT


YARA_REPORT_FORMAT = "payloadlab-yara-report"
MAX_YARA_FILE_BYTES = 20_000_000
MAX_YARA_RULE_BYTES = 200_000
MAX_YARA_RULE_MATCHES = 200
MAX_YARA_INSTANCES = 1000
SAMPLE_YARA_RULE = '''rule PayloadLab_DemoMarkers : lab_demo
{
    meta:
        description = "Find harmless PayloadLab teaching markers"
    strings:
        $marker = "LAB_MARKER" ascii wide
        $command = "demo_command" ascii wide
    condition:
        any of them
}
'''


def _load_yara():
    """Prefer the project's optional wheel; never install packages at runtime."""
    import importlib
    import importlib.machinery
    import importlib.util
    if "yara" in sys.modules:
        module = sys.modules["yara"]
    else:
        vendor = config.PROJECT_DIR / ".vendor"
        spec = importlib.machinery.PathFinder.find_spec("yara", [str(vendor)])
        try:
            if spec is None:
                module = importlib.import_module("yara")
            else:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                sys.modules["yara"] = module
        except (ImportError, OSError) as error:
            raise ValueError("YARA is unavailable. In the project folder run: python -m pip install --only-binary=:all: --target .vendor -r requirements.txt") from error
    version = str(getattr(module, "__version__", ""))
    version_parts = re.match(r"(\d+)\.(\d+)\.(\d+)", version)
    if version_parts is None or tuple(map(int, version_parts.groups()[:2])) < (4, 3) or not callable(getattr(module, "compile", None)):
        raise ValueError("Use yara-python 4.3 or newer from requirements.txt for static rule testing.")
    return module


def yara_status():
    try:
        engine = _load_yara()
        return {"available": True, "version": engine.__version__, "detail": f"YARA {engine.__version__} ready for static file/text scans."}
    except ValueError as error:
        return {"available": False, "version": None, "detail": str(error)}


def _checked_yara_rules(source):
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Enter YARA rules or load the sample rules first.")
    try:
        encoded = source.encode("utf-8")
    except UnicodeError as error:
        raise ValueError("YARA rules must contain valid UTF-8 text.") from error
    if len(encoded) > MAX_YARA_RULE_BYTES:
        raise ValueError("The YARA rules file must be at most 200 KB.")
    return source


def read_yara_rules(path):
    source = Path(path).expanduser()
    with source.open("rb") as handle:
        data = handle.read(MAX_YARA_RULE_BYTES + 1)
    if len(data) > MAX_YARA_RULE_BYTES:
        raise ValueError("The YARA rules file must be at most 200 KB.")
    try:
        return _checked_yara_rules(data.decode("utf-8-sig"))
    except UnicodeError as error:
        raise ValueError("Open a UTF-8 .yar or .yara rules file.") from error


def _checked_yara_data(data):
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("YARA scans accept bytes from a file or UTF-8 text.")
    if len(data) > MAX_YARA_FILE_BYTES:
        raise ValueError("The YARA scan input must be at most 20 MB.")
    return bytes(data)


def _run_yara_engine(data, rules_source, timeout):
    """Called only in the bounded helper process; no target is executed."""
    engine = _load_yara()
    engine.set_config(max_match_data=128, max_strings_per_rule=1000)
    compiled = engine.compile(source=rules_source, includes=False)
    runtime_warnings = []
    rule_count = 0

    def warn(kind, message):
        runtime_warnings.append(str(message)[:500])
        return engine.CALLBACK_ABORT

    def match_callback(match):
        nonlocal rule_count
        rule_count += 1
        return engine.CALLBACK_ABORT if rule_count > MAX_YARA_RULE_MATCHES else engine.CALLBACK_CONTINUE

    matches = compiled.match(data=data, timeout=timeout, warnings_callback=warn,
        console_callback=lambda message: None, callback=match_callback,
        which_callbacks=engine.CALLBACK_MATCHES)
    if runtime_warnings:
        raise ValueError("YARA stopped after a runtime warning: " + runtime_warnings[0])
    if rule_count > MAX_YARA_RULE_MATCHES:
        raise ValueError("More than 200 rules matched. Use a smaller rule set.")
    total_instances = sum(len(string_match.instances) for match in matches for string_match in match.strings)
    rows, stored, truncated = [], 0, total_instances > MAX_YARA_INSTANCES
    for match in matches:
        instances = []
        for string_match in match.strings:
            for instance in string_match.instances:
                if stored >= MAX_YARA_INSTANCES:
                    truncated = True
                    break
                raw = bytes(instance.matched_data)[:128]
                instances.append({"identifier": string_match.identifier, "offset": instance.offset,
                    "length": instance.matched_length, "preview_hex": raw.hex(),
                    "preview_text": "".join(chr(byte) if 32 <= byte <= 126 else f"\\x{byte:02x}" for byte in raw),
                    "preview_truncated": instance.matched_length > len(raw)})
                stored += 1
            if stored >= MAX_YARA_INSTANCES:
                break
        rows.append({"rule": match.rule, "namespace": match.namespace,
                     "tags": list(match.tags), "strings": instances})
    return {"engine_version": engine.__version__, "matches": rows,
            "matched": bool(matches), "summary": {"rules_matched": len(rows),
            "stored_instances": stored, "truncated": truncated},
            "warnings": [str(item)[:1000] for item in getattr(compiled, "warnings", [])][:20]}


def _yara_worker_main():
    """JSON-only worker entry point. Rules are YARA text, never Python code."""
    limit = ((MAX_YARA_FILE_BYTES + 2) // 3) * 4 + MAX_YARA_RULE_BYTES * 6 + 4096
    try:
        incoming = sys.stdin.buffer.read(limit + 1)
        if len(incoming) > limit:
            raise ValueError("YARA worker request is too large.")
        request = json.loads(incoming.decode("utf-8"))
        if not isinstance(request, dict) or not isinstance(request.get("data"), str):
            raise ValueError("Invalid YARA worker request.")
        data = _checked_yara_data(base64.b64decode(request["data"], validate=True))
        rules_source = _checked_yara_rules(request.get("rules"))
        timeout = positive_integer(request.get("timeout"), "Scan timeout", 15)
        result = _run_yara_engine(data, rules_source, timeout)
        response = {"ok": True, "result": result}
    except Exception as error:
        response = {"ok": False, "error": f"{type(error).__name__}: {error}"[:2000]}
    sys.stdout.write(json.dumps(response, ensure_ascii=True, allow_nan=False))
    sys.stdout.flush()
    return 0 if response["ok"] else 1


def _checked_yara_result(result, data):
    """Require a complete helper response before calling a scan successful."""
    message = "The YARA helper returned an invalid or incomplete result."
    if not isinstance(result, dict) or type(result.get("matched")) is not bool:
        raise ValueError(message)
    version, matches, summary = result.get("engine_version"), result.get("matches"), result.get("summary")
    if not isinstance(version, str) or re.fullmatch(r"\d+\.\d+\.\d+[.\w+-]*", version) is None:
        raise ValueError(message)
    if not isinstance(matches, list) or len(matches) > MAX_YARA_RULE_MATCHES or not isinstance(summary, dict):
        raise ValueError(message)
    stored = 0
    for match in matches:
        if not isinstance(match, dict):
            raise ValueError(message)
        for field in ("rule", "namespace"):
            if not isinstance(match.get(field), str) or not 1 <= len(match[field]) <= 1000:
                raise ValueError(message)
        tags, instances = match.get("tags"), match.get("strings")
        if not isinstance(tags, list) or any(not isinstance(tag, str) or len(tag) > 1000 for tag in tags):
            raise ValueError(message)
        if not isinstance(instances, list) or len(instances) > MAX_YARA_INSTANCES:
            raise ValueError(message)
        stored += len(instances)
        for entry in instances:
            if not isinstance(entry, dict) or not isinstance(entry.get("identifier"), str):
                raise ValueError(message)
            offset, length, preview = entry.get("offset"), entry.get("length"), entry.get("preview_hex")
            if type(offset) is not int or type(length) is not int or min(offset, length) < 0 or offset + length > len(data):
                raise ValueError(message)
            if not isinstance(preview, str) or len(preview) > 256 or len(preview) % 2 or re.fullmatch(r"[0-9a-f]*", preview) is None:
                raise ValueError(message)
            raw = bytes.fromhex(preview)
            if len(raw) > length or raw != data[offset:offset + len(raw)]:
                raise ValueError(message)
            expected = "".join(chr(byte) if 32 <= byte <= 126 else f"\\x{byte:02x}" for byte in raw)
            if entry.get("preview_text") != expected or type(entry.get("preview_truncated")) is not bool or entry["preview_truncated"] != (len(raw) < length):
                raise ValueError(message)
    if stored > MAX_YARA_INSTANCES or result["matched"] != bool(matches):
        raise ValueError(message)
    if type(summary.get("rules_matched")) is not int or summary["rules_matched"] != len(matches):
        raise ValueError(message)
    if type(summary.get("stored_instances")) is not int or summary["stored_instances"] != stored or type(summary.get("truncated")) is not bool:
        raise ValueError(message)
    if summary["truncated"] and stored != MAX_YARA_INSTANCES:
        raise ValueError(message)
    warnings = result.get("warnings")
    if not isinstance(warnings, list) or len(warnings) > 20 or any(not isinstance(item, str) or len(item) > 1000 for item in warnings):
        raise ValueError(message)
    return {"engine_version": version, "matched": result["matched"], "matches": matches,
            "summary": summary, "warnings": warnings}


def scan_yara_bytes(data, rules_source, source_name="Typed text", timeout=5):
    """Compile and scan in a timed subprocess, then return static observations."""
    data = _checked_yara_data(data)
    rules_source = _checked_yara_rules(rules_source)
    positive_integer(timeout, "Scan timeout", 15)
    if not isinstance(source_name, str) or not source_name or len(source_name) > 500:
        raise ValueError("Choose a short scan source name.")
    source_name.encode("utf-8")
    status = yara_status()
    if not status["available"]:
        raise ValueError(status["detail"])
    request = json.dumps({"data": base64.b64encode(data).decode("ascii"),
                          "rules": rules_source, "timeout": timeout}, ensure_ascii=True)
    env = {name: os.environ[name] for name in ("SystemRoot", "WINDIR", "TEMP", "TMP") if name in os.environ}
    with tempfile.TemporaryDirectory(prefix="payloadlab_yara_") as directory:
        try:
            process = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(config.PROJECT_DIR / "paymain.py"), "--yara-worker"],
                input=request, text=True, encoding="utf-8", capture_output=True,
                cwd=directory, env=env, shell=False, timeout=timeout + 4,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except subprocess.TimeoutExpired as error:
            raise ValueError("YARA compilation or scanning timed out. No completed result was recorded.") from error
    try:
        response = json.loads(process.stdout)
    except (ValueError, UnicodeError) as error:
        raise ValueError("The YARA helper stopped without a completed result.") from error
    if not isinstance(response, dict) or response.get("ok") is not True or process.returncode != 0:
        detail = response.get("error", "The engine stopped unexpectedly.") if isinstance(response, dict) else "Invalid engine response."
        raise ValueError(f"YARA scan failed: {str(detail)[:2000]}")
    result = _checked_yara_result(response.get("result"), data)
    return {"format": YARA_REPORT_FORMAT, "version": 1, "created_utc": utc_now(),
            "source_name": source_name, "source_bytes": len(data),
            "source_sha256": hashlib.sha256(data).hexdigest(),
            "rules_sha256": hashlib.sha256(rules_source.encode("utf-8")).hexdigest(),
            "rules_source": rules_source, "completed": True, **result,
            "scope": "Static YARA rule matches only. A no-match result does not establish that a file is safe."}


def scan_yara_file(path, rules_source, timeout=5):
    source = Path(path).expanduser()
    with source.open("rb") as handle:
        data = handle.read(MAX_YARA_FILE_BYTES + 1)
    return scan_yara_bytes(_checked_yara_data(data), rules_source, source_name=source.name, timeout=timeout)
