"""Extract bounded printable strings from PE and ELF data without execution."""

import csv
import hashlib
import re
from pathlib import Path

from .binary_tools import _safe_binary_source_name
from .common import utc_now


import heapq as _strings_heapq
import struct as _strings_struct

STRINGS_REPORT_FORMAT = "payloadlab-executable-strings"
MAX_EXECUTABLE_BYTES = 20_000_000
MAX_EXTRACTED_STRINGS = 5000
MAX_EXTRACTED_STRING_CHARS = 1000
STATIC_STRING_ENCODINGS = ("ascii", "utf-16le", "utf-16be")


def _executable_range(data, offset, size, label):
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise ValueError(f"{label} extends beyond the file.")


def _executable_unpack(data, fmt, offset, label):
    _executable_range(data, offset, _strings_struct.calcsize(fmt), label)
    return _strings_struct.unpack_from(fmt, data, offset)


def _executable_label(raw, fallback):
    value = "".join(chr(byte) if 32 <= byte <= 126 else "?" for byte in raw[:128])
    return value.strip() or fallback


def _parse_pe_sections(data):
    _executable_range(data, 0, 64, "DOS header")
    pe_offset = _executable_unpack(data, "<I", 0x3c, "PE header pointer")[0]
    if pe_offset < 64:
        raise ValueError("The PE header overlaps the DOS header.")
    _executable_range(data, pe_offset, 24, "PE and COFF headers")
    if data[pe_offset:pe_offset + 4] != b"PE\x00\x00":
        raise ValueError("The DOS header does not point to a PE signature.")
    machine, count, _, _, _, optional_size, _ = _executable_unpack(
        data, "<HHIIIHH", pe_offset + 4, "COFF header"
    )
    if not machine or not 1 <= count <= 96:
        raise ValueError("PE machine or section count is invalid.")
    optional = pe_offset + 24
    _executable_range(data, optional, optional_size, "PE optional header")
    magic = _executable_unpack(data, "<H", optional, "PE optional-header magic")[0]
    if magic == 0x10b:
        bits, minimum_optional, directories_offset = 32, 96, 92
    elif magic == 0x20b:
        bits, minimum_optional, directories_offset = 64, 112, 108
    else:
        raise ValueError("Only PE32 and PE32+ headers are supported.")
    if optional_size < minimum_optional:
        raise ValueError("The PE optional header is shorter than its declared format.")
    directory_count = _executable_unpack(data, "<I", optional + directories_offset, "PE directory count")[0]
    if directory_count > (optional_size - minimum_optional) // 8:
        raise ValueError("PE data directories extend beyond the optional header.")
    table = optional + optional_size
    _executable_range(data, table, count * 40, "PE section table")
    header_size = _executable_unpack(data, "<I", optional + 60, "PE header size")[0]
    if header_size < table + count * 40 or header_size > len(data):
        raise ValueError("PE SizeOfHeaders does not cover the file headers.")
    sections = []
    for index in range(count):
        row = table + index * 40
        name = _executable_label(data[row:row + 8].split(b"\x00", 1)[0], f"section[{index}]")
        virtual_size, virtual_address, size, offset = _executable_unpack(data, "<IIII", row + 8, "PE section")
        if size:
            _executable_range(data, offset, size, f"PE section {name}")
            if offset < header_size:
                raise ValueError("PE section data overlaps its headers.")
        sections.append({"name": name, "offset": offset, "size": size,
                         "virtual_size": virtual_size, "virtual_address": virtual_address,
                         "type": "section"})
    return {"file_format": "PE", "file_type": "PE32" if bits == 32 else "PE32+",
            "bits": bits, "endianness": "little", "machine": machine,
            "header_bytes": header_size, "sections": sections, "segments": []}


def _parse_elf_sections(data):
    _executable_range(data, 0, 16, "ELF identification")
    elf_class, byte_order = data[4], data[5]
    if elf_class not in (1, 2) or byte_order not in (1, 2) or data[6] != 1:
        raise ValueError("Invalid ELF class, byte order, or identification version.")
    bits = 32 if elf_class == 1 else 64
    endian = "<" if byte_order == 1 else ">"
    header_format = endian + ("HHIIIIIHHHHHH" if bits == 32 else "HHIQQQIHHHHHH")
    header_size = 52 if bits == 32 else 64
    fields = _executable_unpack(data, header_format, 16, "ELF header")
    kind, machine, version, _, phoff, shoff, _, ehsize, phentsize, phnum, shentsize, shnum, shstrndx = fields
    if kind not in (1, 2, 3, 4) or not machine or version != 1 or ehsize < header_size:
        raise ValueError("Invalid ELF type, machine, version, or header size.")
    _executable_range(data, 0, ehsize, "ELF declared header")
    section_format = endian + ("IIIIIIIIII" if bits == 32 else "IIQQQQIIQQ")
    section_size = 40 if bits == 32 else 64
    program_format = endian + ("IIIIIIII" if bits == 32 else "IIQQQQQQ")
    program_size = 32 if bits == 32 else 56
    needs_extended = phnum == 0xffff or shstrndx == 0xffff or (shoff and shnum == 0)
    if needs_extended:
        if not shoff or shoff < ehsize or shentsize < section_size:
            raise ValueError("ELF extended counts require a valid section-zero header.")
        zero = _executable_unpack(data, section_format, shoff, "ELF section zero")
        if shnum == 0:
            shnum = zero[5]
        if shstrndx == 0xffff:
            shstrndx = zero[6]
        if phnum == 0xffff:
            phnum = zero[7]
    if shnum > 4096 or phnum > 4096:
        raise ValueError("ELF header table exceeds the 4096-entry analysis limit.")
    if shoff and not shnum:
        raise ValueError("ELF section offset has no valid section count.")
    raw_sections = []
    if shnum:
        if shoff < ehsize or shentsize < section_size:
            raise ValueError("Invalid ELF section table offset or entry size.")
        _executable_range(data, shoff, shnum * shentsize, "ELF section table")
        for index in range(shnum):
            row = _executable_unpack(data, section_format, shoff + index * shentsize, "ELF section")
            name_index, section_type, _, address, offset, size, _, _, _, _ = row
            file_size = 0 if section_type in (0, 8) else size
            if file_size:
                _executable_range(data, offset, file_size, "ELF section contents")
            raw_sections.append({"name_index": name_index, "section_type": section_type,
                                 "offset": offset, "size": file_size, "virtual_size": size,
                                 "virtual_address": address})
    elif shstrndx:
        raise ValueError("ELF section-name table index exists without sections.")
    names = b""
    if shstrndx:
        if shstrndx >= len(raw_sections) or raw_sections[shstrndx]["section_type"] != 3:
            raise ValueError("Invalid ELF section-name string table.")
        name_section = raw_sections[shstrndx]
        names = data[name_section["offset"]:name_section["offset"] + name_section["size"]]
    sections = []
    for index, section in enumerate(raw_sections):
        name_index = section.pop("name_index")
        name = f"section[{index}]"
        if name_index and shstrndx:
            if name_index >= len(names):
                raise ValueError("ELF section-name offset extends beyond its string table.")
            end = names.find(b"\x00", name_index)
            if end < 0:
                raise ValueError("ELF section name is not null-terminated.")
            name = _executable_label(names[name_index:end], name)
        sections.append(dict(section, name=name, type="section"))
    segments = []
    if phnum:
        if phoff < ehsize or phentsize < program_size:
            raise ValueError("Invalid ELF program table offset or entry size.")
        _executable_range(data, phoff, phnum * phentsize, "ELF program table")
        for index in range(phnum):
            row = _executable_unpack(data, program_format, phoff + index * phentsize, "ELF program header")
            if bits == 32:
                program_type, offset, address, _, size, memory_size, flags, alignment = row
            else:
                program_type, flags, offset, address, _, size, memory_size, alignment = row
            if size:
                _executable_range(data, offset, size, "ELF segment contents")
            if program_type == 1:
                if size > memory_size:
                    raise ValueError("ELF LOAD file size exceeds its memory size.")
                segments.append({"name": f"LOAD[{index}]", "offset": offset, "size": size,
                                 "virtual_size": memory_size, "virtual_address": address,
                                 "flags": flags, "alignment": alignment, "type": "segment"})
    return {"file_format": "ELF", "file_type": f"ELF{bits}", "bits": bits,
            "endianness": "little" if byte_order == 1 else "big", "machine": machine,
            "header_bytes": ehsize, "sections": sections, "segments": segments}


def _ascii_string_candidates(data, min_length):
    pattern = re.compile(rb"[\x20-\x7e]{%d,}" % min_length)
    for match in pattern.finditer(data):
        start, end = match.span()
        yield {"offset": start, "encoding": "ascii",
               "text": data[start:min(end, start + MAX_EXTRACTED_STRING_CHARS)].decode("ascii"),
               "original_length": end - start, "truncated": end - start > MAX_EXTRACTED_STRING_CHARS}


def _utf16_string_candidates(data, min_length, encoding, alignment):
    little = encoding == "utf-16le"
    codec = "utf-16-le" if little else "utf-16-be"
    nonzero = re.compile(rb"[^\x00]")
    index, start, count, characters = alignment, None, 0, []
    bulk_after = 0
    while index + 1 < len(data):
        # Once the displayed text is full, count long printable runs in C rather
        # than visiting millions of code units in Python. Strict decoding also
        # preserves surrogate-pair boundaries and code-point lengths.
        if count >= MAX_EXTRACTED_STRING_CHARS and index >= bulk_after and index + 1024 <= len(data):
            end = min(index + 8192, len(data) - (len(data) - index) % 2)
            try:
                chunk = data[index:end].decode(codec)
            except UnicodeDecodeError:
                chunk = ""
            if chunk and chunk.isprintable():
                count += len(chunk)
                index = end
                continue
            bulk_after = index + 1024
        unit = data[index] | data[index + 1] << 8 if little else data[index] << 8 | data[index + 1]
        if unit == 0 and start is None:
            following_nonzero = nonzero.search(data, index + 2)
            if following_nonzero is None:
                break
            position = following_nonzero.start()
            index = position - (position - alignment) % 2
            continue
        width, character = 2, None
        if 0xd800 <= unit <= 0xdbff and index + 3 < len(data):
            following = data[index + 2] | data[index + 3] << 8 if little else data[index + 2] << 8 | data[index + 3]
            if 0xdc00 <= following <= 0xdfff:
                character = chr(0x10000 + ((unit - 0xd800) << 10) + following - 0xdc00)
                width = 4
        elif not 0xd800 <= unit <= 0xdfff:
            character = chr(unit)
        if character is not None and character.isprintable():
            if start is None:
                start = index
            count += 1
            if count <= MAX_EXTRACTED_STRING_CHARS:
                characters.append(character)
        else:
            if count >= min_length:
                yield {"offset": start, "encoding": encoding, "text": "".join(characters),
                       "original_length": count, "truncated": count > MAX_EXTRACTED_STRING_CHARS}
            start, count, characters = None, 0, []
            bulk_after = 0
        index += width
    if count >= min_length:
        yield {"offset": start, "encoding": encoding, "text": "".join(characters),
               "original_length": count, "truncated": count > MAX_EXTRACTED_STRING_CHARS}


def _strings_section_name(offset, structure):
    # Associate the starting file offset, preferring sections over LOAD segments.
    for area in structure["sections"] + structure["segments"]:
        if area["size"] and area["offset"] <= offset < area["offset"] + area["size"]:
            return area["name"]
    if offset < structure["header_bytes"]:
        return "headers"
    return "unmapped / overlay"


def inspect_executable_bytes(data, source_name="sample", min_length=4, encodings=None):
    """Extract heuristic printable strings from bounded, validated PE/ELF headers.

    This validates headers and file-backed table ranges, not loader acceptance or
    runtime behavior. Input bytes are never loaded as code or executed.
    """
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_EXECUTABLE_BYTES:
        raise ValueError(f"Choose PE/ELF bytes no larger than {MAX_EXECUTABLE_BYTES:,} bytes.")
    data = bytes(data)
    if type(min_length) is not int or not 3 <= min_length <= 64:
        raise ValueError("Minimum string length must be an integer from 3 to 64.")
    if encodings is None:
        encodings = list(STATIC_STRING_ENCODINGS)
    elif isinstance(encodings, str):
        encodings = [encodings]
    if not isinstance(encodings, (list, tuple, set, frozenset)) or not encodings:
        raise ValueError("Choose at least one string encoding.")
    if any(not isinstance(value, str) or value not in STATIC_STRING_ENCODINGS for value in encodings):
        raise ValueError("Choose ascii, utf-16le, or utf-16be strings.")
    encodings = [value for value in STATIC_STRING_ENCODINGS if value in encodings]
    if data.startswith(b"MZ"):
        structure = _parse_pe_sections(data)
    elif data.startswith(b"\x7fELF"):
        structure = _parse_elf_sections(data)
    else:
        raise ValueError("Only files with valid PE or ELF headers can be inspected.")
    generators = []
    if "ascii" in encodings:
        generators.append(_ascii_string_candidates(data, min_length))
    for encoding in ("utf-16le", "utf-16be"):
        if encoding in encodings:
            for alignment in (0, 1):
                generators.append(_utf16_string_candidates(data, min_length, encoding, alignment))
    ranks = {value: index for index, value in enumerate(STATIC_STRING_ENCODINGS)}
    merged = _strings_heapq.merge(*generators, key=lambda item: (item["offset"], ranks[item["encoding"]]))
    strings, limit_reached = [], False
    for item in merged:
        if len(strings) == MAX_EXTRACTED_STRINGS:
            limit_reached = True
            break
        item["section"] = _strings_section_name(item["offset"], structure)
        strings.append(item)
    long_count = sum(item["truncated"] for item in strings)
    name = _safe_binary_source_name(source_name)
    return {
        "format": STRINGS_REPORT_FORMAT, "version": 1, "created_utc": utc_now(),
        "source_name": name, "file_name": name, "source_bytes": len(data),
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "min_length": min_length, "encodings": encodings,
        "scope": "Heuristic printable-string extraction from PE/ELF file bytes; no execution.",
        **structure, "strings": strings, "total_strings": len(strings),
        "counts": {value: sum(item["encoding"] == value for item in strings) for value in encodings},
        "truncated": bool(limit_reached or long_count),
        "truncation": {"string_limit_reached": limit_reached, "long_strings_truncated": long_count,
                       "max_strings": MAX_EXTRACTED_STRINGS, "max_string_characters": MAX_EXTRACTED_STRING_CHARS},
    }


def inspect_executable_file(path, min_length=4, encodings=None):
    source = Path(path).expanduser()
    if source.stat().st_size > MAX_EXECUTABLE_BYTES:
        raise ValueError("PE/ELF input exceeds the 20 MB analysis limit.")
    with source.open("rb") as handle:
        data = handle.read(MAX_EXECUTABLE_BYTES + 1)
    return inspect_executable_bytes(data, source.name, min_length, encodings)


def _checked_strings_report(report):
    if not isinstance(report, dict) or report.get("format") != STRINGS_REPORT_FORMAT:
        raise ValueError("This is not an executable-strings report.")
    if type(report.get("version")) is not int or report["version"] != 1:
        raise ValueError("Unsupported executable-strings report version.")
    for field in ("source_name", "file_type", "source_sha256", "created_utc"):
        if not isinstance(report.get(field), str):
            raise ValueError("Executable-strings report metadata is invalid.")
        report[field].encode("utf-8")
    if type(report.get("source_bytes")) is not int or not 0 <= report["source_bytes"] <= MAX_EXECUTABLE_BYTES:
        raise ValueError("Invalid executable-strings file length.")
    items = report.get("strings")
    if (not isinstance(items, list) or len(items) > MAX_EXTRACTED_STRINGS
            or type(report.get("total_strings")) is not int or report["total_strings"] != len(items)
            or type(report.get("truncated")) is not bool):
        raise ValueError("Invalid executable-strings result count.")
    for item in items:
        if not isinstance(item, dict) or type(item.get("offset")) is not int or not 0 <= item["offset"] < report["source_bytes"]:
            raise ValueError("Invalid string file offset.")
        if item.get("encoding") not in STATIC_STRING_ENCODINGS or not isinstance(item.get("text"), str):
            raise ValueError("Invalid extracted string encoding or text.")
        if len(item["text"]) > MAX_EXTRACTED_STRING_CHARS or not isinstance(item.get("section"), str):
            raise ValueError("Invalid extracted string length or section.")
        item["text"].encode("utf-8")
        item["section"].encode("utf-8")
    return report


def render_strings_text(report):
    """Render a plain report; offsets always refer to the original file bytes."""
    _checked_strings_report(report)
    lines = ["PE/ELF static string inspection", f"File: {report['source_name']}",
             f"Type: {report['file_type']} | Bytes: {report['source_bytes']:,}",
             f"SHA-256: {report['source_sha256']}", f"Strings returned: {report['total_strings']}",
             f"Truncated: {report['truncated']}", "No input code was executed.", ""]
    for item in report["strings"]:
        suffix = f" [truncated from {item['original_length']} characters]" if item.get("truncated") else ""
        lines.append(f"0x{item['offset']:08x}  {item['encoding']:<9}  {item['section']}  {item['text']}{suffix}")
    return "\n".join(lines)


def write_strings_text(report, path):
    destination = Path(path).expanduser()
    document = render_strings_text(report)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="") as handle:
        handle.write(document)
    return destination.resolve()


def write_strings_csv(report, path):
    """Create a spreadsheet-safe CSV without changing extracted source strings."""
    _checked_strings_report(report)
    def cell(value):
        text = str(value)
        index = 0
        while index < len(text) and (text[index].isspace() or ord(text[index]) < 32
                                    or ord(text[index]) == 127 or text[index] == "\ufeff"):
            index += 1
        leading_control = bool(text) and (ord(text[0]) < 32 or ord(text[0]) == 127)
        return "'" + text if leading_control or text[index:index + 1] in ("=", "+", "-", "@") else text
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source_name", "file_type", "offset", "offset_hex", "encoding", "section", "text", "truncated", "original_length"])
        for item in report["strings"]:
            writer.writerow([cell(report["source_name"]), report["file_type"], item["offset"], f"0x{item['offset']:08x}",
                             item["encoding"], cell(item["section"]), cell(item["text"]),
                             "Yes" if item.get("truncated") else "No", item.get("original_length", len(item["text"]))])
    return destination.resolve()
