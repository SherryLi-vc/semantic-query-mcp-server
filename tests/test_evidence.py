import unittest

from src.semantic_query.evidence import validate_evidence


class EvidenceValidationTests(unittest.TestCase):
    def setUp(self):
        self.sources = {
            "s1": "The sky is blue.",
            "s2": "café au lait",  # decomposed: c a f e + U+0301 (5 code points)
            "s3": "hi \U0001f30d\U0001f64b ok",  # emoji, code points not graphemes
        }

    # --- happy paths -------------------------------------------------
    def test_valid_match(self):
        validate_evidence("MATCH", [{"source_id": "s1", "quote": "blue", "start": 11, "end": 15}], self.sources)

    def test_valid_conflict(self):
        validate_evidence(
            "CONFLICT",
            [{"source_id": "s1", "quote": "sky", "start": 4, "end": 7}],
            self.sources,
        )

    def test_unknown_allows_empty_evidence(self):
        validate_evidence("UNKNOWN", [], self.sources)

    def test_unknown_with_valid_evidence_passes(self):
        validate_evidence("UNKNOWN", [{"source_id": "s1", "quote": "sky", "start": 4, "end": 7}], self.sources)

    def test_multiple_valid_items(self):
        validate_evidence(
            "MATCH",
            [
                {"source_id": "s1", "quote": "The sky", "start": 0, "end": 7},
                {"source_id": "s1", "quote": "blue.", "start": 11, "end": 16},
            ],
            self.sources,
        )

    # --- code point offsets, no normalization -----------------------
    def test_multilingual_code_point_offsets(self):
        # Built with chr() so the decomposed form is unambiguous: c a f e U+0301 = 5 code points.
        sources = {"s2": "cafe" + chr(0x301) + " au lait"}
        self.assertEqual(5, sources["s2"].index(" "))
        validate_evidence("MATCH", [{"source_id": "s2", "quote": "cafe" + chr(0x301), "start": 0, "end": 5}], sources)

    def test_no_normalization_precomposed_quote_rejected(self):
        # NFC "caf" + U+00E9 is a different code point sequence; no normalization is applied.
        sources = {"s2": "cafe" + chr(0x301) + " au lait"}
        with self.assertRaises(ValueError):
            validate_evidence(
                "MATCH",
                [{"source_id": "s2", "quote": "caf" + chr(0xE9), "start": 0, "end": 4}],
                sources,
            )

    def test_decomposed_quote_against_nfc_source_rejected(self):
        sources = {"s2": "caf" + chr(0xE9) + " au lait"}
        with self.assertRaises(ValueError):
            validate_evidence(
                "MATCH",
                [{"source_id": "s2", "quote": "cafe" + chr(0x301), "start": 0, "end": 5}],
                sources,
            )

    def test_emoji_offsets_count_code_points(self):
        # "hi " is 3 code points, then two emoji code points, then " ok".
        validate_evidence(
            "MATCH",
            [{"source_id": "s3", "quote": "\U0001f30d\U0001f64b", "start": 3, "end": 5}],
            self.sources,
        )

    def test_emoji_forged_span_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence(
                "MATCH",
                [{"source_id": "s3", "quote": "\U0001f30d\U0001f64b", "start": 3, "end": 4}],
                self.sources,
            )

    # --- forged quotes ----------------------------------------------
    def test_forged_quote_not_in_source(self):
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "green", "start": 11, "end": 16}], self.sources)

    def test_forged_quote_at_wrong_offset(self):
        # "sky" occurs at 4..7, not 0..3; exact offsets are required.
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": 0, "end": 3}], self.sources)

    def test_forged_quote_embedded_but_offsets_wrong(self):
        # "is" appears at 8..10; claiming 9..11 gives "s " which is not "is".
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "is", "start": 9, "end": 11}], self.sources)

    def test_forged_quote_on_unknown_still_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence("UNKNOWN", [{"source_id": "s1", "quote": "green", "start": 0, "end": 5}], self.sources)

    def test_repeated_valid_items_allowed(self):
        item = {"source_id": "s1", "quote": "sky", "start": 4, "end": 7}
        validate_evidence("MATCH", [item, dict(item)], self.sources)

    def test_repeated_forged_item_rejected(self):
        item = {"source_id": "s1", "quote": "ocean", "start": 4, "end": 7}
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [item, dict(item)], self.sources)

    def test_one_bad_item_poisons_whole_list(self):
        with self.assertRaises(ValueError):
            validate_evidence(
                "MATCH",
                [
                    {"source_id": "s1", "quote": "sky", "start": 4, "end": 7},
                    {"source_id": "s1", "quote": "green", "start": 11, "end": 16},
                ],
                self.sources,
            )

    # --- missing evidence -------------------------------------------
    def test_match_requires_evidence(self):
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [], self.sources)

    def test_conflict_requires_evidence(self):
        with self.assertRaises(ValueError):
            validate_evidence("CONFLICT", [], self.sources)

    def test_missing_required_key(self):
        for missing in ("source_id", "quote", "start", "end"):
            item = {"source_id": "s1", "quote": "sky", "start": 4, "end": 7}
            del item[missing]
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                validate_evidence("MATCH", [item], self.sources)

    # --- malformed items --------------------------------------------
    def test_evidence_must_be_a_list(self):
        for bad in (None, "x", {"source_id": "s1"}, ("a",)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_evidence("MATCH", bad, self.sources)

    def test_item_must_be_a_dict(self):
        for bad in (None, "sky", 42, ["sky"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_evidence("MATCH", [bad], self.sources)

    def test_unexpected_extra_key_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence(
                "MATCH",
                [{"source_id": "s1", "quote": "sky", "start": 4, "end": 7, "note": "x"}],
                self.sources,
            )

    def test_source_id_must_be_nonempty_string(self):
        for bad in ("", None, 1, True, b"s1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_evidence("MATCH", [{"source_id": bad, "quote": "sky", "start": 4, "end": 7}], self.sources)

    def test_quote_must_be_string(self):
        for bad in (None, 42, True, b"sky"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_evidence("MATCH", [{"source_id": "s1", "quote": bad, "start": 4, "end": 7}], self.sources)

    def test_blank_quote_rejected(self):
        for blank in ("", " ", "\t\n", "　"):
            with self.subTest(blank=repr(blank)), self.assertRaises(ValueError):
                validate_evidence("MATCH", [{"source_id": "s1", "quote": blank, "start": 0, "end": 0}], self.sources)

    def test_bool_offsets_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": True, "end": 7}], self.sources)
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": 4, "end": True}], self.sources)

    def test_non_int_offsets_rejected(self):
        for bad in (4.0, "4", None, [], 4 + 0j):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": bad, "end": 7}], self.sources)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": 4, "end": bad}], self.sources)

    def test_negative_offsets_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": -1, "end": 3}], self.sources)
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": 4, "end": -1}], self.sources)

    def test_start_greater_than_end_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": 7, "end": 4}], self.sources)

    def test_offsets_out_of_range_rejected(self):
        # len("The sky is blue.") == 16; no clamping like slicing would do.
        self.assertEqual(16, len(self.sources["s1"]))
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": 4, "end": 17}], self.sources)
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": 17, "end": 17}], self.sources)

    def test_full_source_span_is_valid(self):
        full = self.sources["s1"]
        validate_evidence("MATCH", [{"source_id": "s1", "quote": full, "start": 0, "end": len(full)}], self.sources)

    def test_empty_span_rejected_even_with_empty_quote(self):
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "s1", "quote": "", "start": 4, "end": 4}], self.sources)

    def test_unhashable_status_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence([], [], self.sources)

    # --- unauthorized sources ---------------------------------------
    def test_unauthorized_source_id_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence("MATCH", [{"source_id": "nope", "quote": "sky", "start": 4, "end": 7}], self.sources)

    def test_unauthorized_source_id_rejected_on_unknown(self):
        with self.assertRaises(ValueError):
            validate_evidence("UNKNOWN", [{"source_id": "nope", "quote": "sky", "start": 4, "end": 7}], self.sources)

    def test_non_dict_sources_rejected(self):
        for bad in (None, [], "s1", [("s1", "x")]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_evidence("MATCH", [{"source_id": "s1", "quote": "sky", "start": 4, "end": 7}], bad)

    def test_empty_key_in_sources_rejected(self):
        with self.assertRaises(ValueError):
            validate_evidence("UNKNOWN", [], {"": "x"})

    # --- statuses ----------------------------------------------------
    def test_invalid_status_rejected(self):
        for bad in ("match", "Match", "MATCH ", "", "PARTIAL", None, True, 1):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_evidence(bad, [], self.sources)

    def test_invalid_status_rejected_even_with_valid_evidence(self):
        with self.assertRaises(ValueError):
            validate_evidence("match", [{"source_id": "s1", "quote": "sky", "start": 4, "end": 7}], self.sources)


if __name__ == "__main__":
    unittest.main()
