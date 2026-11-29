"""Small shared text validation, timestamps and checksums."""

from datetime import datetime, timezone
import hashlib
from .config import (
    MAX_OUTPUT_CHARS,
)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def check_text(text, limit=MAX_OUTPUT_CHARS):
    if not isinstance(text, str):
        raise ValueError("Input must be text.")
    if len(text) > limit:
        raise ValueError(f"Text exceeds the {limit:,}-character limit.")


def positive_integer(value, name, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{name} must be an integer from 1 to {maximum}.")
    return value


def text_checksum(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
