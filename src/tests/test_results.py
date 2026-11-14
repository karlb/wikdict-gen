# vim: set fileencoding=utf-8 :
import os
import unittest
import sqlite3
from itertools import chain

import scoring

INFER_DB = "dictionaries/infer.sqlite3"


def _matching_rows(conn, tuples, columns="*"):
    """infer_grouped rows matching any (from_lang, to_lang, from_vocable, trans)
    tuple, where trans matches as a substring of trans_list."""
    where = " OR ".join(
        "(from_lang = ? AND to_lang = ? "
        "AND from_vocable = ? AND trans_list LIKE '%' || ? || '%')"
        for _ in tuples
    )
    return conn.execute(
        "SELECT " + columns + " FROM infer_grouped WHERE " + where,
        list(chain(*tuples)),
    ).fetchall()


@unittest.skipUnless(
    os.path.exists(INFER_DB), "needs a built " + INFER_DB + " (run `make infer`)"
)
class TestInferResults(unittest.TestCase):
    def test_dont_expect(self):
        dont_expect = [
            ("de", "sv", "gehen", "åka"),
        ]

        conn = sqlite3.connect(INFER_DB)
        self.addCleanup(conn.close)
        self.assertEqual(_matching_rows(conn, dont_expect), [])

    def test_expect(self):
        expect = [
            ("de", "sv", "gehen", "gå"),
            # waiting for https://bitbucket.org/serasset/dbnary/issues/10/
            # ('de', 'en', 'nur', 'only'),
        ]

        conn = sqlite3.connect(INFER_DB)
        self.addCleanup(conn.close)
        found = _matching_rows(
            conn, expect, "from_lang, to_lang, from_vocable, trans_list, score"
        )

        def best_match(ex):
            matches = [f for f in found if f[:3] == ex[:3] and ex[3] in f[3]]
            if not matches:
                return None
            return sorted(matches, key=lambda f: -f[4])[0]

        missing = []
        for ex in expect:
            match = best_match(ex)
            if not match:
                missing.append([ex, "missing"])
                continue
            score = match[4]
            if score < scoring.IS_GOOD_THRESHOLD:
                missing.append([ex, "too low score: {}".format(score)])

        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
