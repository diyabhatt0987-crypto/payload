"""Regression checks for the encoded-text input expected by Decode."""
import unittest

from payloadlab import api
from ui.model import LabModel


class DecodeInputTests(unittest.TestCase):
    def test_plaintext_xor_input_has_a_useful_error(self):
        model = LabModel()
        model.decoded_text = "previous decoded text"
        with self.assertRaisesRegex(ValueError, "encoded hex"):
            model.decode("hello @my name", "xor", "1")
        self.assertEqual(model.decoded_text, "previous decoded text")

    def test_xor_output_restores_with_the_same_text_key(self):
        for original in ("hello", "नमस्ते 🌸", "", "  Hello\r\n\x00  "):
            with self.subTest(original=original):
                encoded = api.encode_xor(original, "1")
                self.assertEqual(LabModel().decode(encoded, "xor", "1"), original)

    def test_invalid_and_odd_hex_are_rejected(self):
        for value in ("hello", "0g", "123"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "encoded hex"):
                api.decode_xor(value, "1")

    def test_external_hex_and_base64_inputs_still_work(self):
        self.assertEqual(LabModel().decode("59545D5D5E", "xor", "1"), "hello")
        self.assertEqual(LabModel().decode("aGVsbG8=", "base64"), "hello")


if __name__ == "__main__":
    unittest.main()
