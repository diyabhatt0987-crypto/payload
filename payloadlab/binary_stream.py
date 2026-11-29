"""Disk-backed binary file operations shared by the desktop and terminal."""

import base64
import binascii
import hashlib
import io
import json
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryFile

from .binary_tools import (
    BINARY_BUNDLE_FORMAT, BINARY_METHODS, _safe_binary_source_name, binary_preview,
    parse_binary_json, validate_binary_bundle, validate_binary_metadata,
)
from .common import utc_now
from .config import MAX_OUTPUT_CHARS
from .transforms import xor_transform


# A multiple of three keeps Base64 padding confined to the last block.
BLOCK_BYTES = 3 * 64 * 1024
PREVIEW_CHARS = 4096
METADATA_BYTES = 64_000


def encoded_length(size, method):
    return 4 * ((size + 2) // 3) if method == "base64" else 2 * size


def read_file_metadata(handle):
    """Return metadata and a reader positioned at the encoded JSON string."""
    size = handle.seek(0, 2)
    handle.seek(0)
    if size <= MAX_OUTPUT_CHARS + METADATA_BYTES:
        # Includes earlier bundles with escaped JSON strings or a UTF-8 BOM.
        bundle = validate_binary_bundle(parse_binary_json(handle.read(size)))
        return bundle, io.BytesIO(bundle.pop("output").encode("ascii"))

    # Only the string containing the encoded bytes is large. Parse the other
    # fields with the regular JSON decoder, regardless of their ordering.
    head = handle.read(METADATA_BYTES)
    field = re.search(rb'(?<!\\)"output"\s*:\s*"', head)
    if field is None:
        raise ValueError("Missing encoded output in binary bundle.")
    start = field.end()
    tail_start = max(start, size - METADATA_BYTES)
    handle.seek(tail_start)
    tail = handle.read(METADATA_BYTES)
    end_quote = tail.find(b'"')
    if end_quote < 0:
        raise ValueError("Incomplete binary bundle.")
    metadata = parse_binary_json(head[:start - 1] + b"null" + tail[end_quote + 1:])
    validate_binary_metadata(metadata)
    if "output" not in metadata or metadata.pop("output") is not None:
        raise ValueError("Invalid binary output field.")
    length = tail_start + end_quote - start
    if length != encoded_length(metadata["source_bytes"], metadata["method"]):
        raise ValueError("Encoded length does not match the binary source size.")
    handle.seek(start)
    return metadata, handle


@contextmanager
def new_buffer():
    """Transfer ownership on success and discard an incomplete result on error."""
    handle = TemporaryFile(mode="w+b")
    try:
        yield handle
        handle.flush()
    except BaseException:
        handle.close()
        raise


def decoded_blocks(reader, metadata):
    remaining = metadata["source_bytes"]
    method = metadata["method"]
    while remaining:
        count = min(BLOCK_BYTES, remaining)
        encoded = reader.read(encoded_length(count, method))
        if method == "base64":
            data = base64.b64decode(encoded, validate=True)
            if base64.b64encode(data) != encoded:
                raise ValueError("Noncanonical Base64 in binary bundle.")
        else:
            data = binascii.unhexlify(encoded)
        if len(data) != count:
            raise ValueError("Binary bundle contains a truncated or invalid block.")
        yield encoded, data
        remaining -= count


class BinaryFileSession:
    """Hold one file and its verified result using automatically removed temp files."""

    def __init__(self):
        self.raw = None
        self.encoded = None
        self.name = ""
        self.size = 0
        self.metadata = None

    def close(self):
        for handle in (self.raw, self.encoded):
            if handle is not None:
                handle.close()
        self.raw = self.encoded = self.metadata = None

    def load(self, path):
        path = Path(path).expanduser()
        with new_buffer() as raw, path.open("rb") as source:
            shutil.copyfileobj(source, raw, BLOCK_BYTES)
            size = raw.tell()
        self.close()
        self.name, self.size, self.raw = path.name, size, raw
        return {"name": self.name, "size": self.size, "preview": self.raw_preview()}

    def raw_preview(self):
        self.raw.seek(0)
        return binary_preview(self.raw.read(256), total_size=self.size)

    def encoded_preview(self):
        self.encoded.seek(0)
        sample = self.encoded.read(PREVIEW_CHARS + 1)
        text = sample[:PREVIEW_CHARS].decode("ascii")
        if len(sample) > PREVIEW_CHARS:
            text += "\n… Preview only. Save encoded text for the complete output."
        return text

    def encode(self, method, key=None):
        if self.raw is None:
            raise ValueError("Choose or restore a binary file first.")
        if method not in BINARY_METHODS:
            raise ValueError("Choose Base64 or XOR for binary input.")
        if method == "xor":
            xor_transform(b"", key)
        digest = hashlib.sha256()
        offset = 0
        self.raw.seek(0)
        with new_buffer() as output:
            while block := self.raw.read(BLOCK_BYTES):
                digest.update(block)
                if method == "base64":
                    encoded = base64.b64encode(block)
                else:
                    encoded = binascii.hexlify(xor_transform(block, key, offset=offset))
                output.write(encoded)
                offset += len(block)
            metadata = {
                "format": BINARY_BUNDLE_FORMAT, "version": 1, "created_utc": utc_now(),
                "method": method, "source_name": _safe_binary_source_name(self.name),
                "source_bytes": offset, "source_sha256": digest.hexdigest(),
            }
            self._verify(output, metadata, key)
        if self.encoded is not None:
            self.encoded.close()
        self.encoded, self.metadata = output, metadata
        return metadata

    def open_bundle(self, path):
        with new_buffer() as output, Path(path).expanduser().open("rb") as source:
            metadata, reader = read_file_metadata(source)
            for encoded, _ in decoded_blocks(reader, metadata):
                output.write(encoded)
        self.close()
        self.name, self.size = metadata["source_name"], metadata["source_bytes"]
        self.encoded, self.metadata = output, metadata
        return metadata

    @staticmethod
    def _verify(encoded, metadata, key, destination=None):
        digest = hashlib.sha256()
        offset = 0
        encoded.seek(0)
        if metadata["method"] == "xor":
            xor_transform(b"", key)
        for _, block in decoded_blocks(encoded, metadata):
            if metadata["method"] == "xor":
                block = xor_transform(block, key, offset=offset)
            digest.update(block)
            if destination is not None:
                destination.write(block)
            offset += len(block)
        if digest.hexdigest() != metadata["source_sha256"]:
            raise ValueError("Binary checksum mismatch. Check the XOR key or bundle contents.")

    def restore(self, key=None):
        if self.metadata is None:
            raise ValueError("Open a binary bundle or encode a file first.")
        with new_buffer() as raw:
            self._verify(self.encoded, self.metadata, key, raw)
        if self.raw is not None:
            self.raw.close()
        self.raw = raw
        return self.raw_preview()

    def save(self, kind, path):
        if self.metadata is None:
            raise ValueError("Open a binary bundle or encode a file first.")
        if kind not in ("bytes", "bundle", "output"):
            raise ValueError("Choose binary bytes, encoded text or a bundle.")
        source = self.raw if kind == "bytes" else self.encoded
        if source is None:
            raise ValueError("Restore the binary bytes first.")
        destination = Path(path).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        source.seek(0)
        target = destination.open("xb")
        try:
            with target:
                if kind == "bundle":
                    header = json.dumps(self.metadata, ensure_ascii=True, indent=2)
                    target.write(header[:-2].encode("ascii") + b',\n  "output": "')
                shutil.copyfileobj(source, target, BLOCK_BYTES)
                if kind == "bundle":
                    target.write(b'"\n}\n')
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        return destination.resolve()
