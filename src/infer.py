import os
import sqlite3
import string
from contextlib import closing
from itertools import permutations

from helper import PIPE_SEP, dict_dir, supported_langs
import scoring


def collect_all(pairs=None, **kwargs):
    """Collect the processed pairs (default: every supported permutation) into a
    fresh all_trans in one process.

    Replaces a Makefile shell loop of 650 per-pair runs: one interpreter
    start instead of 650, no per-pair DELETE scan over the growing table, and a
    missing processed pair aborts the build instead of being swallowed by the
    loop's exit status.
    """
    if pairs is None:
        pairs = permutations(supported_langs, 2)
    with closing(sqlite3.connect(f"{dict_dir()}/infer.sqlite3")) as conn:
        conn.execute("DROP TABLE IF EXISTS all_trans")
        conn.execute(
            """
            CREATE TABLE all_trans(
                from_lang text NOT NULL,
                to_lang text NOT NULL,
                lexentry text,
                sense_num text,
                sense text NOT NULL,
                from_vocable text NOT NULL,
                to_vocable text NOT NULL,
                from_importance float NOT NULL,
                to_importance float NOT NULL
            );
        """
        )
        for from_lang, to_lang in pairs:
            path = f"{dict_dir()}/processed/{from_lang}-{to_lang}.sqlite3"
            if not os.path.exists(path):
                raise SystemExit(f"No {path}; build the processed pairs first.")
            conn.execute("ATTACH DATABASE ? AS processed", [path])
            conn.execute(
                """
                INSERT INTO all_trans
                SELECT ?, ?, lexentry, sense_num, coalesce(sense, ''),
                    written_rep, trans, from_importance, to_importance
                FROM processed.translation
            """,
                [from_lang, to_lang],
            )
            conn.commit()
            conn.execute("DETACH DATABASE processed")
        merge_stress(conn)
        conn.commit()


STRESS_MARKS = str.maketrans("", "", "\u0301\u0300")  # combining acute, grave


def strip_stress(word):
    return word.translate(STRESS_MARKS)


def merge_stress(conn):
    """Key targets on their unstressed form.

    Some editions mark stress (en: ве́чер), others and the headwords don't
    (вечер), so one word shipped twice and pivot joins on it failed.
    Stressed forms that map to a single plain form are stripped here and
    restored for display in infer.sql; ambiguous ones (за́мок/замо́к) stay.
    """
    conn.create_function("strip_stress", 1, strip_stress, deterministic=True)
    conn.executescript(
        """
        DROP TABLE IF EXISTS stressed;
        CREATE TABLE stressed AS
        SELECT to_lang AS lang, strip_stress(to_vocable) AS plain,
            min(to_vocable) AS stressed
        FROM all_trans
        WHERE to_lang IN ('ru', 'bg')  -- elsewhere the marks are junk (tr parà)
            AND (instr(to_vocable, char(769)) OR instr(to_vocable, char(768)))
        GROUP BY 1, 2
        HAVING count(DISTINCT to_vocable) = 1;
        CREATE UNIQUE INDEX stressed_idx ON stressed(lang, plain);

        UPDATE all_trans SET to_vocable = strip_stress(to_vocable)
        WHERE (to_lang, to_vocable) IN (SELECT lang, stressed FROM stressed);
    """
    )


class AggByScore:
    def __init__(self):
        self.trans_list = []

    def step(self, trans, score):
        self.trans_list.append((trans, score))

    def finalize(self):
        result = []
        min_score = 0
        trans_list = sorted(self.trans_list, key=lambda x: -x[1])
        step = scoring.AGG_SCORE_STEP
        if trans_list and trans_list[0][1] < scoring.IS_GOOD_THRESHOLD:
            step = scoring.FALLBACK_AGG_STEP
        for trans, score in trans_list:
            if score >= min_score:
                result.append(trans)
            else:
                break
            min_score += step
        return PIPE_SEP.join(result)


def render_sql():
    """Read src/infer.sql and substitute the scoring constants from scoring.py
    (plain SQL can't import Python)."""
    with open("src/infer.sql") as f:
        return string.Template(f.read()).substitute(
            direct_score=scoring.DIRECT_SCORE,
            reverse_score=scoring.REVERSE_SCORE,
            reverse_corrob=scoring.REVERSE_CORROBORATION,
            indirect_mult=scoring.INDIRECT_MULTIPLIER,
            indirect_floor=scoring.INDIRECT_FLOOR,
        )


def infer(**kwargs):
    with closing(sqlite3.connect(f"{dict_dir()}/infer.sqlite3")) as conn:
        conn.create_aggregate("agg_by_score", 2, AggByScore)
        conn.executescript(render_sql())
        conn.isolation_level = None
        conn.execute("ANALYZE main")
