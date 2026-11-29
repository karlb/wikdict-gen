# vim: set fileencoding=utf-8 :
import unittest
import sqlite3

import scoring
from infer import AggByScore


class TestInfer(unittest.TestCase):
    def test_entity(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.create_aggregate("agg_by_score", 2, AggByScore)
        cur = conn.cursor()
        cur.execute(
            """
            SELECT agg_by_score(trans, score)
            FROM (
                SELECT 'Haus' AS trans, 30 AS score
                UNION ALL
                SELECT 'Hütte' AS trans, 2 AS score
                UNION ALL
                SELECT 'Wohnung' AS trans, 100 AS score
            )
        """
        )
        self.assertEqual(cur.fetchall(), [("Wohnung | Haus",)])


class TestAggByScore(unittest.TestCase):
    def agg(self, *pairs):
        a = AggByScore()
        for trans, score in pairs:
            a.step(trans, score)
        return a.finalize()

    def test_empty(self):
        self.assertEqual(AggByScore().finalize(), "")

    def test_boundary_step(self):
        # The diversity gate raises the bar by AGG_SCORE_STEP per kept target
        # (0, then the step, ...). A target scored *exactly* at the bar is kept;
        # the first one below it stops the list.
        step = scoring.AGG_SCORE_STEP
        self.assertEqual(
            self.agg(("a", 100), ("b", step), ("c", step - 1)), "a | b"
        )

    def test_fallback_step(self):
        # Groups below the is_good threshold use the smaller fallback step.
        step = scoring.FALLBACK_AGG_STEP
        self.assertEqual(self.agg(("a", 12), ("b", step)), "a | b")
        self.assertEqual(self.agg(("a", 12), ("b", step - 1)), "a")


class TestRenderSql(unittest.TestCase):
    def test_no_leftover_placeholders(self):
        """infer.sql substitutes cleanly from scoring.py (guards new ${...})."""
        import infer

        sql = infer.render_sql()
        self.assertNotIn("${", sql)
        self.assertIn(f"{scoring.DIRECT_SCORE} AS score", sql)


class TestSibling(unittest.TestCase):
    def test_pivot_counts_once(self):
        """no hund -> de Hund -> ga. en "dog" lists hund and madra: +10 for madra.
        de backlinks (10) and is a sibling too, but counts once."""
        import infer

        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute(
            """CREATE TABLE all_trans(from_lang, to_lang, lexentry, sense_num,
            sense, from_vocable, to_vocable, from_importance, to_importance)"""
        )
        conn.executemany(
            "INSERT INTO all_trans VALUES (?, ?, ?, NULL, ?, ?, ?, 1, 1)",
            [
                ("no", "de", "nor/hund", "", "hund", "Hund"),
                ("de", "no", "deu/Hund", "", "Hund", "hund"),
                ("de", "ga", "deu/Hund", "", "Hund", "madra"),
                ("de", "ga", "deu/Hund", "", "Hund", "cú"),
                ("en", "no", "eng/dog", "animal", "dog", "hund"),
                ("en", "ga", "eng/dog", "animal", "dog", "madra"),
            ],
        )
        infer.merge_stress(conn)
        conn.create_aggregate("agg_by_score", 2, AggByScore)
        conn.executescript(infer.render_sql())
        rows = dict(conn.execute(
            "SELECT to_vocable, score FROM infer WHERE from_lang = 'no' AND to_lang = 'ga'"
        ))
        self.assertEqual(rows, {"madra": 20, "cú": 10})


class TestFloor(unittest.TestCase):
    def test_missed_backlink_scores_floor(self):
        """de Hund backlinks to no bikkje, not hund: hund -> madra still scores the floor."""
        import infer

        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute(
            """CREATE TABLE all_trans(from_lang, to_lang, lexentry, sense_num,
            sense, from_vocable, to_vocable, from_importance, to_importance)"""
        )
        conn.executemany(
            "INSERT INTO all_trans VALUES (?, ?, ?, NULL, '', ?, ?, 1, 1)",
            [
                ("no", "de", "nor/hund", "hund", "Hund"),
                ("de", "no", "deu/Hund", "Hund", "bikkje"),
                ("de", "ga", "deu/Hund", "Hund", "madra"),
            ],
        )
        infer.merge_stress(conn)
        conn.create_aggregate("agg_by_score", 2, AggByScore)
        conn.executescript(infer.render_sql())
        rows = dict(conn.execute(
            "SELECT from_vocable, score FROM infer WHERE from_lang = 'no' AND to_lang = 'ga'"
        ))
        self.assertEqual(rows, {"hund": scoring.INDIRECT_FLOOR})


class TestStress(unittest.TestCase):
    def test_stress_variants_merge(self):
        """ве́чер (en edition) and вечер (de edition) ship once, stressed."""
        import infer

        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute(
            """CREATE TABLE all_trans(from_lang, to_lang, lexentry, sense_num,
            sense, from_vocable, to_vocable, from_importance, to_importance)"""
        )
        conn.executemany(
            "INSERT INTO all_trans VALUES (?, ?, ?, NULL, '', ?, ?, 1, 1)",
            [
                ("de", "ru", "deu/Abend", "Abend", "вечер"),
                ("de", "en", "deu/Abend", "Abend", "evening"),
                ("en", "ru", "eng/evening", "evening", "ве́чер"),
                ("en", "ru", "eng/castle", "castle", "за́мок"),
                ("en", "ru", "eng/lock", "lock", "замо́к"),
            ],
        )
        infer.merge_stress(conn)
        conn.create_aggregate("agg_by_score", 2, AggByScore)
        conn.executescript(infer.render_sql())
        rows = dict(conn.execute(
            "SELECT from_vocable, trans_list FROM infer_grouped "
            "WHERE from_lang = 'de' AND to_lang = 'ru'"
        ).fetchall())
        self.assertEqual(rows, {"Abend": "ве́чер"})
        # Ambiguous plain form: both stressed variants are kept as they are.
        self.assertEqual(
            sorted(r for (r,) in conn.execute(
                "SELECT to_vocable FROM infer WHERE from_lang = 'en' AND to_lang = 'ru'"
            )),
            ["ве́чер", "за́мок", "замо́к"],
        )


if __name__ == "__main__":
    unittest.main()
