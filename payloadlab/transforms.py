"""Reversible text encodings, obfuscation layers and restorable bundles."""

import base64
import json
import random
import re
import string
from .common import (
    check_text,
    positive_integer,
    text_checksum,
    utc_now,
)
from .config import (
    BUNDLE_FORMAT,
    FORMAT_VERSION,
    MAX_INPUT_CHARS,
    MAX_LAYERS,
    MAX_OUTPUT_CHARS,
    METHODS,
)


ROT13_TABLE = str.maketrans(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    "NOPQRSTUVWXYZABCDEFGHIJKLMnopqrstuvwxyzabcdefghijklm",
)


NOISE_ALPHABET = string.ascii_letters + string.digits + "_~"


RANDOM = random.SystemRandom()


def encode_base64(text):
    check_text(text)
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def decode_base64(encoded_text):
    check_text(encoded_text)
    return base64.b64decode(encoded_text, validate=True).decode("utf-8")


def xor_transform(data, key):
    """Apply a repeating UTF-8 key to bytes; applying it twice restores bytes."""
    if not isinstance(key, str) or not key:
        raise ValueError("XOR key cannot be empty.")
    key_bytes = key.encode("utf-8")
    return bytes(
        byte ^ key_bytes[index % len(key_bytes)]
        for index, byte in enumerate(data)
    )


def encode_xor(text, key):
    check_text(text)
    return xor_transform(text.encode("utf-8"), key).hex()


def decode_xor(encoded_hex, key):
    check_text(encoded_hex)
    try:
        encoded_bytes = bytes.fromhex(encoded_hex)
    except ValueError as error:
        raise ValueError("XOR decoding needs encoded hex: pairs of 0-9 or A-F.") from error
    return xor_transform(encoded_bytes, key).decode("utf-8")


def rot13_transform(text):
    check_text(text)
    return text.translate(ROT13_TABLE)


def apply_layer(text, method, key=None, chunk_size=3, noise_count=1):
    """Return transformed text and the metadata required to reverse this layer."""
    check_text(text)
    if method == "base64":
        output, metadata = encode_base64(text), {}
    elif method == "xor":
        output, metadata = encode_xor(text, key), {}
    elif method == "rot13":
        output, metadata = rot13_transform(text), {}
    elif method == "insert":
        positive_integer(noise_count, "Noise count", 10)
        parts = []
        for character in text:
            parts.append(character)
            parts.extend(RANDOM.choice(NOISE_ALPHABET) for _ in range(noise_count))
        output = "".join(parts)
        metadata = {"stride": noise_count + 1, "source_length": len(text)}
    elif method == "split":
        positive_integer(chunk_size, "Chunk size", 1000)
        chunks = [text[index:index + chunk_size] for index in range(0, len(text), chunk_size)]
        output = json.dumps(chunks, ensure_ascii=False, separators=(",", ":"))
        metadata = {}
    elif method == "escape":
        output = "".join(f"\\x{byte:02x}" for byte in text.encode("utf-8"))
        metadata = {}
    elif method == "reverse":
        output, metadata = text[::-1], {}
    else:
        raise ValueError(f"Unknown transformation: {method}")
    check_text(output)
    return output, metadata


def reverse_layer(text, method, metadata=None, key=None):
    check_text(text)
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise ValueError("Layer metadata must be a JSON object.")
    if method == "base64":
        return decode_base64(text)
    if method == "xor":
        return decode_xor(text, key)
    if method == "rot13":
        return rot13_transform(text)
    if method == "reverse":
        return text[::-1]
    if method == "insert":
        stride = metadata.get("stride")
        length = metadata.get("source_length")
        if type(stride) is not int or not 2 <= stride <= 11:
            raise ValueError("Invalid insertion stride in bundle.")
        if type(length) is not int or length < 0 or len(text) != length * stride:
            raise ValueError("Insertion metadata does not match the output.")
        return text[::stride]
    if method == "split":
        chunks = json.loads(text)
        if not isinstance(chunks, list) or not all(isinstance(chunk, str) for chunk in chunks):
            raise ValueError("Split output must be a JSON array containing only strings.")
        return "".join(chunks)
    if method == "escape":
        if re.fullmatch(r"(?:\\x[0-9a-fA-F]{2})*", text) is None:
            raise ValueError(r"Escape input must contain only \xNN byte sequences.")
        hex_text = "".join(text[index + 2:index + 4] for index in range(0, len(text), 4))
        return bytes.fromhex(hex_text).decode("utf-8")
    raise ValueError(f"Unknown transformation: {method}")


def transform_text(text, methods, key=None, chunk_size=3, noise_count=1):
    """Create a versioned bundle. XOR keys are deliberately not stored."""
    check_text(text, MAX_INPUT_CHARS)
    if not isinstance(methods, (list, tuple)) or not 1 <= len(methods) <= MAX_LAYERS:
        raise ValueError(f"Choose between 1 and {MAX_LAYERS} transformation layers.")
    output = text
    layers = []
    for method in methods:
        if not isinstance(method, str) or method not in METHODS:
            raise ValueError(f"Unknown transformation: {method}")
        output, metadata = apply_layer(output, method, key, chunk_size, noise_count)
        layers.append({"method": method, "metadata": metadata})
    return {
        "format": BUNDLE_FORMAT,
        "version": FORMAT_VERSION,
        "created_utc": utc_now(),
        "layers": layers,
        "output": output,
        "source_characters": len(text),
        "source_sha256": text_checksum(text),
        "xor_key_required": "xor" in methods,
    }


def validate_bundle(bundle):
    """Check bundle structure without decoding it or requesting an XOR key."""
    if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
        raise ValueError("This is not a transformation bundle.")
    if type(bundle.get("version")) is not int or bundle["version"] != FORMAT_VERSION:
        raise ValueError("Unsupported bundle version.")
    layers = bundle.get("layers")
    if not isinstance(layers, list) or not 1 <= len(layers) <= MAX_LAYERS:
        raise ValueError("Bundle has an invalid layer list.")
    for layer in layers:
        if not isinstance(layer, dict) or not isinstance(layer.get("method"), str):
            raise ValueError("Invalid layer entry.")
        if layer["method"] not in METHODS or not isinstance(layer.get("metadata"), dict):
            raise ValueError("Invalid layer method or metadata.")
        if layer["method"] == "insert":
            metadata = layer["metadata"]
            stride, length = metadata.get("stride"), metadata.get("source_length")
            if type(stride) is not int or not 2 <= stride <= 11:
                raise ValueError("Invalid insertion stride in bundle.")
            if type(length) is not int or length < 0 or length * stride > MAX_OUTPUT_CHARS:
                raise ValueError("Invalid insertion length in bundle.")
    expected_hash = bundle.get("source_sha256")
    expected_length = bundle.get("source_characters")
    if not isinstance(expected_hash, str) or re.fullmatch("[0-9a-f]{64}", expected_hash) is None:
        raise ValueError("Bundle source checksum is missing or invalid.")
    if type(expected_length) is not int or not 0 <= expected_length <= MAX_INPUT_CHARS:
        raise ValueError("Invalid source character count.")
    output = bundle.get("output")
    check_text(output)
    try:
        output.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError("Bundle contains invalid Unicode text.") from error
    return bundle


def restore_bundle(bundle, key=None):
    """Reverse layers and verify exact restoration using the source checksum."""
    validate_bundle(bundle)
    layers = bundle["layers"]
    expected_hash = bundle["source_sha256"]
    expected_length = bundle["source_characters"]
    output = bundle["output"]
    for layer in reversed(layers):
        output = reverse_layer(output, layer["method"], layer["metadata"], key)
        check_text(output)
    if len(output) != expected_length or text_checksum(output) != expected_hash:
        raise ValueError("Restoration checksum mismatch. Check the XOR key or bundle contents.")
    return output
