#!/usr/bin/env python3
import unittest

from process import parse_sense_num


class TestParseSenseNum(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(parse_sense_num("1"), "01")
        self.assertEqual(parse_sense_num("1a"), "01a")
        self.assertEqual(parse_sense_num("12"), "12")

    def test_empty_is_none(self):
        self.assertIsNone(parse_sense_num(""))
        self.assertIsNone(parse_sense_num(None))

    def test_no_leading_digit_is_none(self):
        # A senseNumber like "IV" used to raise AssertionError inside a SQLite
        # UDF and abort the pair build; it must degrade to None instead.
        self.assertIsNone(parse_sense_num("IV"))
        self.assertIsNone(parse_sense_num("a"))


if __name__ == "__main__":
    unittest.main()
