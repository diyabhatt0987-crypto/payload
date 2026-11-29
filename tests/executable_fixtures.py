"""Benign byte fixtures for static-parser tests/evidence; never execute them.

Write fixture bytes only with .sample or .bin filenames. These contain fixed
text data and format headers, not a working executable program.
"""
import struct


def static_strings_fixture_payload():
    payload = bytearray(512)
    for offset, value in [
        (0, b"LAB_MARKER_ASCII\x00"),
        (64, b"=1+1\x00"),
        (128, "नमस्ते 🌸".encode("utf-16le") + b"\x00\x00"),
        (257, "नमस्ते 🌸".encode("utf-16be") + b"\x00\x00"),
        (384, b'quoted,"string"\x00'),
    ]:
        payload[offset:offset + len(value)] = value
    return bytes(payload)


def build_static_pe_fixture(bits=32, payload=None):
    if bits not in (32, 64):
        raise ValueError("Choose 32-bit or 64-bit fixture headers.")
    payload = static_strings_fixture_payload() if payload is None else bytes(payload)
    optional_size = 224 if bits == 32 else 240
    pe_offset, header_size = 0x80, 0x200
    raw_size = (len(payload) + 511) // 512 * 512
    data = bytearray(header_size + raw_size)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3c, pe_offset)
    data[pe_offset:pe_offset + 4] = b"PE\x00\x00"
    struct.pack_into("<HHIIIHH", data, pe_offset + 4,
                     0x14c if bits == 32 else 0x8664, 1, 0, 0, 0, optional_size, 0x102 if bits == 32 else 0x22)
    optional = pe_offset + 24
    struct.pack_into("<H", data, optional, 0x10b if bits == 32 else 0x20b)
    struct.pack_into("<II", data, optional + 16, 0, 0x1000)
    if bits == 32:
        struct.pack_into("<II", data, optional + 24, 0x1000, 0x400000)
    else:
        struct.pack_into("<Q", data, optional + 24, 0x140000000)
    struct.pack_into("<II", data, optional + 32, 0x1000, 0x200)
    image_size = 0x1000 + (len(payload) + 4095) // 4096 * 4096
    struct.pack_into("<II", data, optional + 56, max(0x2000, image_size), header_size)
    struct.pack_into("<I", data, optional + (92 if bits == 32 else 108), 16)
    section = optional + optional_size
    data[section:section + 8] = b".rdata\x00\x00"
    struct.pack_into("<IIII", data, section + 8, len(payload), 0x1000, raw_size, header_size)
    struct.pack_into("<I", data, section + 36, 0x40000040)
    data[header_size:header_size + len(payload)] = payload
    return bytes(data)


def build_static_elf_fixture(bits=64, endianness="little", payload=None, include_sections=True):
    if bits not in (32, 64) or endianness not in ("little", "big"):
        raise ValueError("Choose ELF32/64 and little/big byte order.")
    payload = static_strings_fixture_payload() if payload is None else bytes(payload)
    endian = "<" if endianness == "little" else ">"
    header_size, program_size, section_size = (52, 32, 40) if bits == 32 else (64, 56, 64)
    payload_offset = 0x100
    names = b"\x00.rodata\x00.shstrtab\x00"
    names_offset = (payload_offset + len(payload) + 7) // 8 * 8
    section_offset = (names_offset + len(names) + 7) // 8 * 8 if include_sections else 0
    total = section_offset + 3 * section_size if include_sections else payload_offset + len(payload)
    data = bytearray(total)
    data[:16] = b"\x7fELF" + bytes([1 if bits == 32 else 2, 1 if endianness == "little" else 2, 1]) + bytes(9)
    header_format = endian + ("HHIIIIIHHHHHH" if bits == 32 else "HHIQQQIHHHHHH")
    struct.pack_into(header_format, data, 16, 2, 3 if bits == 32 else 62, 1, 0,
                     header_size, section_offset, 0, header_size, program_size, 1,
                     section_size if include_sections else 0, 3 if include_sections else 0,
                     2 if include_sections else 0)
    if bits == 32:
        struct.pack_into(endian + "IIIIIIII", data, header_size, 1, payload_offset,
                         0x400000, 0x400000, len(payload), len(payload), 4, 1)
    else:
        struct.pack_into(endian + "IIQQQQQQ", data, header_size, 1, 4, payload_offset,
                         0x400000, 0x400000, len(payload), len(payload), 1)
    data[payload_offset:payload_offset + len(payload)] = payload
    if include_sections:
        data[names_offset:names_offset + len(names)] = names
        fmt = endian + ("IIIIIIIIII" if bits == 32 else "IIQQQQIIQQ")
        struct.pack_into(fmt, data, section_offset + section_size,
                         1, 1, 2, 0x400000, payload_offset, len(payload), 0, 0, 1, 0)
        struct.pack_into(fmt, data, section_offset + section_size * 2,
                         9, 3, 0, 0, names_offset, len(names), 0, 0, 1, 0)
    return bytes(data)
