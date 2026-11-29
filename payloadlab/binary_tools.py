"""Binary encoding, bundle validation and exact-byte restoration."""

import base64
import hashlib
import json
import re
from pathlib import Path

from . import config
from .common import check_text, utc_now
from .config import MAX_OUTPUT_CHARS
from .transforms import xor_transform


BINARY_BUNDLE_FORMAT = "payloadlab-binary-bundle"
MAX_BINARY_BYTES = 1_000_000
BINARY_METHODS = ("base64", "xor")


def _binary_bytes(data):
    """Accept binary buffers without interpreting an integer as a byte count."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("Binary input must be bytes or a bytearray.")
    if len(data) > MAX_BINARY_BYTES:
        raise ValueError(f"Binary input exceeds the {MAX_BINARY_BYTES:,}-byte limit.")
    return bytes(data)


def _safe_binary_source_name(source_name):
    """Keep a filename label, discarding directories and unsafe filename syntax."""
    if not isinstance(source_name, str):
        raise ValueError("Binary source name must be text.")
    try:
        source_name.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError("Binary source name contains invalid Unicode.") from error
    name = source_name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"^[A-Za-z]:", "", name)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", name).strip().rstrip(" .")
    if not name or name in {".", ".."}:
        name = "sample.bin"
    stem = name.split(".", 1)[0].rstrip(" ").upper()
    if re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", stem):
        name = "_" + name
    return name[:255].rstrip(" .") or "sample.bin"


def read_binary_file(path):
    """Read at most the supported byte count, even if a file grows during reading."""
    source = Path(path).expanduser()
    if source.stat().st_size > MAX_BINARY_BYTES:
        raise ValueError(f"Binary input exceeds the {MAX_BINARY_BYTES:,}-byte limit.")
    with source.open("rb") as handle:
        data = handle.read(MAX_BINARY_BYTES + 1)
    return _binary_bytes(data)


def encode_binary(data, method, key=None, source_name="sample.bin"):
    """Encode bytes as direct Base64 or XOR hex; never store the XOR key."""
    data = _binary_bytes(data)
    if not isinstance(method, str) or method not in BINARY_METHODS:
        raise ValueError("Choose Base64 or XOR for binary input.")
    if method == "base64":
        output = base64.b64encode(data).decode("ascii")
    else:
        output = xor_transform(data, key).hex()
    check_text(output, MAX_OUTPUT_CHARS)
    bundle = {
        "format": BINARY_BUNDLE_FORMAT,
        "version": 1,
        "created_utc": utc_now(),
        "method": method,
        "output": output,
        "source_bytes": len(data),
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "source_name": _safe_binary_source_name(source_name),
    }
    return validate_binary_bundle(bundle)


def encode_binary_file(path, method, key=None):
    """Encode a bounded binary file, recording only its safe filename label."""
    source = Path(path).expanduser()
    return encode_binary(read_binary_file(source), method, key, source.name)


def _binary_encoded_bytes(bundle):
    """Parse stored bytes without applying a key or guessing a text encoding."""
    output, method, size = bundle["output"], bundle["method"], bundle["source_bytes"]
    if not output.isascii():
        raise ValueError("Binary bundle output must contain ASCII encoding characters.")
    if method == "base64":
        if len(output) != 4 * ((size + 2) // 3):
            raise ValueError("Base64 output length does not match the source byte count.")
        try:
            data = base64.b64decode(output, validate=True)
        except ValueError as error:
            raise ValueError("Binary bundle contains invalid Base64 output.") from error
        if len(data) != size or base64.b64encode(data).decode("ascii") != output:
            raise ValueError("Binary bundle must use canonical Base64 output.")
        return data
    if len(output) != size * 2 or re.fullmatch(r"[0-9a-fA-F]*", output) is None:
        raise ValueError("XOR output must be hexadecimal matching the source byte count.")
    return bytes.fromhex(output)


def validate_binary_bundle(bundle):
    """Validate an in-memory binary transformation bundle."""
    validate_binary_metadata(bundle)
    check_text(bundle.get("output"), MAX_OUTPUT_CHARS)
    _binary_encoded_bytes(bundle)
    return bundle


def validate_binary_metadata(bundle):
    """Validate the shared fields before processing encoded data."""
    from datetime import datetime

    if not isinstance(bundle, dict) or bundle.get("format") != BINARY_BUNDLE_FORMAT:
        raise ValueError("This is not a binary transformation bundle.")
    if type(bundle.get("version")) is not int or bundle["version"] != 1:
        raise ValueError("Unsupported binary bundle version.")
    method = bundle.get("method")
    if not isinstance(method, str) or method not in BINARY_METHODS:
        raise ValueError("Invalid binary encoding method.")
    size = bundle.get("source_bytes")
    if type(size) is not int or size < 0:
        raise ValueError("Invalid source byte count in binary bundle.")
    checksum = bundle.get("source_sha256")
    if not isinstance(checksum, str) or re.fullmatch(r"[0-9a-f]{64}", checksum) is None:
        raise ValueError("Invalid source checksum in binary bundle.")
    source_name = bundle.get("source_name")
    if not isinstance(source_name, str) or _safe_binary_source_name(source_name) != source_name:
        raise ValueError("Binary source name must be a safe filename without directories.")
    created = bundle.get("created_utc")
    if not isinstance(created, str) or len(created) > 80:
        raise ValueError("Binary bundle creation time is missing or invalid.")
    try:
        timestamp = datetime.fromisoformat(created)
        if timestamp.tzinfo is None or timestamp.utcoffset().total_seconds() != 0:
            raise ValueError("Creation time must include the UTC time zone.")
    except (ValueError, OverflowError) as error:
        raise ValueError("Binary bundle creation time must be a valid UTC timestamp.") from error
    return bundle


def restore_binary_bundle(bundle, key=None):
    """Restore exact bytes and verify length/hash; inputs are never executed."""
    validate_binary_bundle(bundle)
    stored = _binary_encoded_bytes(bundle)
    data = stored if bundle["method"] == "base64" else xor_transform(stored, key)
    if len(data) != bundle["source_bytes"] or hashlib.sha256(data).hexdigest() != bundle["source_sha256"]:
        raise ValueError("Binary checksum mismatch. Check the XOR key or bundle contents.")
    return data


def read_binary_bundle(path):
    """Read bounded UTF-8 JSON, rejecting non-finite numbers and duplicate fields."""
    source = Path(path).expanduser()
    file_limit = MAX_OUTPUT_CHARS + 64_000
    if source.stat().st_size > file_limit:
        raise ValueError("Binary bundle file is too large.")
    with source.open("rb") as handle:
        raw = handle.read(file_limit + 1)
    if len(raw) > file_limit:
        raise ValueError("Binary bundle file is too large.")

    return validate_binary_bundle(parse_binary_json(raw))


def parse_binary_json(raw):
    def reject_constant(value):
        raise ValueError(f"Invalid JSON number in binary bundle: {value}")

    def unique_fields(pairs):
        result = {}
        for name, value in pairs:
            if name in result:
                raise ValueError(f"Duplicate JSON field in binary bundle: {name}")
            result[name] = value
        return result

    return json.loads(
        raw.decode("utf-8-sig"), parse_constant=reject_constant,
        object_pairs_hook=unique_fields,
    )


def write_binary_output(data, path):
    """Create an exact byte file without overwriting an existing destination."""
    data = _binary_bytes(data)
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as handle:
        handle.write(data)
    return destination.resolve()


def list_binary_bundles(directory=None):
    """List standalone binary bundles without decoding with or asking for keys."""
    if directory is None:
        directory = config.REPORTS_DIR
    directory = Path(directory)
    if not directory.exists():
        return []
    entries = []
    for path in directory.iterdir():
        try:
            if not path.is_file() or path.suffix.lower() != ".json":
                continue
            from .binary_stream import read_file_metadata
            with path.open("rb") as handle:
                bundle, _ = read_file_metadata(handle)
            entries.append({
                "path": path,
                "method": bundle["method"],
                "xor_key_required": bundle["method"] == "xor",
                "modified_ns": path.stat().st_mtime_ns,
            })
        except (ValueError, OSError, RecursionError):
            continue
    return sorted(entries, key=lambda item: (item["modified_ns"], item["path"].name), reverse=True)


def binary_preview(data, limit=256, *, total_size=None):
    """Return hex rows, keeping arbitrary binary data out of Unicode decoding."""
    data = _binary_bytes(data)
    if type(limit) is not int or not 0 <= limit <= MAX_BINARY_BYTES:
        raise ValueError(f"Preview limit must be an integer from 0 to {MAX_BINARY_BYTES:,}.")
    shown = data[:limit]
    total = len(data) if total_size is None else total_size
    lines = [f"{total:,} bytes total | {len(shown):,} bytes shown (hex)"]
    if not total:
        lines.append("(empty binary input)")
    elif not shown:
        lines.append("(preview hidden)")
    for offset in range(0, len(shown), 16):
        row = " ".join(f"{byte:02x}" for byte in shown[offset:offset + 16])
        lines.append(f"{offset:08x}  {row}")
    if len(shown) < total:
        lines.append(f"... {total - len(shown):,} additional bytes not shown")
    return "\n".join(lines)
