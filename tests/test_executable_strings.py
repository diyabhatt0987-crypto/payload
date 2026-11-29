"""Static PE/ELF parser regressions. Fixtures contain data and are never run."""
import csv
import struct
import sys
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
for directory in (ROOT, Path(__file__).resolve().parent):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))
from payloadlab import api as lab
from executable_fixtures import build_static_pe_fixture, build_static_elf_fixture

UNICODE_TEXT = "\u0928\u092e\u0938\u094d\u0924\u0947 \U0001f338"

class ExecutableStringTests(unittest.TestCase):
    def test_formats_encodings_and_exact_offsets(self):
        for bits in (32, 64):
            cases = [(build_static_pe_fixture(bits), 512, ".rdata", "PE32" if bits == 32 else "PE32+")]
            cases += [(build_static_elf_fixture(bits, endian), 256, ".rodata", f"ELF{bits}") for endian in ("little", "big")]
            for data, base, label, file_type in cases:
                with self.subTest(file_type=file_type, endian=data[5]):
                    report = lab.inspect_executable_bytes(data, "fixture.sample")
                    self.assertEqual(report["file_type"], file_type)
                    self.assertEqual(report["file_name"], report["source_name"])
                    for encoding, offset, text in [("ascii", 0, "LAB_MARKER_ASCII"), ("utf-16le", 128, UNICODE_TEXT), ("utf-16be", 257, UNICODE_TEXT)]:
                        self.assertTrue(any(s["encoding"] == encoding and s["offset"] == base + offset and s["text"] == text and s["section"] == label for s in report["strings"]))
                    offsets = [s["offset"] for s in report["strings"]]
                    self.assertEqual(offsets, sorted(offsets))
                    self.assertEqual(report["total_strings"], len(report["strings"]))

    def test_sectionless_elf_uses_load_segments(self):
        for bits in (32, 64):
            for endian in ("little", "big"):
                report = lab.inspect_executable_bytes(build_static_elf_fixture(bits, endian, include_sections=False), encodings=["ascii"])
                self.assertTrue(any(s["text"] == "LAB_MARKER_ASCII" and s["section"] == "LOAD[0]" for s in report["strings"]))

    def test_pe_malformed_bounds(self):
        original = build_static_pe_fixture()
        changes = [("<I", 0x3c, len(original) + 1), ("<H", 0x86, 97), ("<H", 0x94, 1), ("<H", 0x98, 0x107), ("<I", 0x98 + 60, 1), ("<I", 0x178 + 16, 0xffffffff), ("<I", 0x178 + 20, 0xffffffff)]
        for fmt, offset, value in changes:
            data = bytearray(original); struct.pack_into(fmt, data, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                lab.inspect_executable_bytes(data)

    def test_elf_malformed_offsets_counts_and_sizes(self):
        for bits in (32, 64):
            for endian_name, endian in [("little", "<"), ("big", ">")]:
                original = build_static_elf_fixture(bits, endian_name)
                fmt = endian + ("HHIIIIIHHHHHH" if bits == 32 else "HHIQQQIHHHHHH")
                fields = list(struct.unpack_from(fmt, original, 16))
                for field, value in [(2, 0), (4, len(original) + 1), (5, len(original) + 1), (8, 1), (10, 1), (12, 99)]:
                    data = bytearray(original); modified = list(fields); modified[field] = value
                    struct.pack_into(fmt, data, 16, *modified)
                    with self.subTest(bits=bits, endian=endian, field=field), self.assertRaises(ValueError):
                        lab.inspect_executable_bytes(data)
                data = bytearray(original); section_size = 40 if bits == 32 else 64
                struct.pack_into(endian + "I", data, fields[5] + section_size, 999)
                with self.assertRaises(ValueError): lab.inspect_executable_bytes(data)

    def test_elf_extended_counts(self):
        for bits in (32, 64):
            for byte_order, endian in [("little", "<"), ("big", ">")]:
                data = bytearray(build_static_elf_fixture(bits, byte_order))
                fmt = endian + ("HHIIIIIHHHHHH" if bits == 32 else "HHIQQQIHHHHHH")
                fields = list(struct.unpack_from(fmt, data, 16)); section_offset = fields[5]
                fields[9], fields[11], fields[12] = 0xffff, 0, 0xffff
                struct.pack_into(fmt, data, 16, *fields)
                struct.pack_into(endian + ("I" if bits == 32 else "Q"), data, section_offset + (20 if bits == 32 else 32), 3)
                struct.pack_into(endian + "II", data, section_offset + (24 if bits == 32 else 40), 2, 1)
                report = lab.inspect_executable_bytes(data, encodings=["ascii"])
                self.assertEqual(len(report["sections"]), 3)
                self.assertEqual(len(report["segments"]), 1)

    def test_unknown_short_headers_and_options(self):
        for data in [b"", b"not executable", b"MZ", b"\x7fELF", build_static_pe_fixture()[:-1], build_static_elf_fixture()[:-1]]:
            with self.subTest(size=len(data)), self.assertRaises(ValueError): lab.inspect_executable_bytes(data)
        data = build_static_pe_fixture()
        for minimum in [True, 2, 65, "4"]:
            with self.assertRaises(ValueError): lab.inspect_executable_bytes(data, min_length=minimum)
        for encodings in [[], ["utf-8"], [False], {}]:
            with self.assertRaises(ValueError): lab.inspect_executable_bytes(data, encodings=encodings)
        report = lab.inspect_executable_bytes(data, encodings=["ascii"])
        self.assertTrue(all(s["encoding"] == "ascii" for s in report["strings"]))

    def test_elf_table_resource_limit(self):
        data = bytearray(build_static_elf_fixture())
        fields = list(struct.unpack_from("<HHIQQQIHHHHHH", data, 16))
        fields[11] = 4097
        struct.pack_into("<HHIQQQIHHHHHH", data, 16, *fields)
        with self.assertRaisesRegex(ValueError, "4096"):
            lab.inspect_executable_bytes(data)

    def test_string_and_result_limits_are_explicit(self):
        long = lab.inspect_executable_bytes(build_static_pe_fixture(payload=b"A" * 1200 + b"\x00"), encodings=["ascii"])
        self.assertTrue(any(s["original_length"] == 1200 and len(s["text"]) == 1000 and s["truncated"] for s in long["strings"]))
        self.assertTrue(long["truncated"])
        many = lab.inspect_executable_bytes(build_static_pe_fixture(payload=b"ABCD\x00" * 5100), encodings=["ascii"])
        self.assertEqual(many["total_strings"], 5000)
        self.assertTrue(many["truncation"]["string_limit_reached"])

    def test_exact_file_csv_unicode_and_no_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="payloadlab-strings-test-") as folder:
            root = Path(folder); source = root / "fixture.sample"
            source.write_bytes(build_static_pe_fixture())
            report = lab.inspect_executable_file(source)
            self.assertEqual(report["source_name"], source.name)
            text, csv_path = root / "strings.txt", root / "strings.csv"
            lab.write_strings_text(report, text); lab.write_strings_csv(report, csv_path)
            self.assertIn(UNICODE_TEXT, text.read_text(encoding="utf-8"))
            with csv_path.open(encoding="utf-8-sig", newline="") as handle: rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), report["total_strings"])
            self.assertTrue(any(row["text"] == "'=1+1" for row in rows))
            self.assertTrue(any(row["text"] == UNICODE_TEXT for row in rows))
            for writer, path in [(lab.write_strings_text, text), (lab.write_strings_csv, csv_path)]:
                before = path.read_bytes()
                with self.assertRaises(FileExistsError): writer(report, path)
                self.assertEqual(path.read_bytes(), before)

if __name__ == "__main__":
    unittest.main()
