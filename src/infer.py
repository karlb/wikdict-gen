import os
import sqlite3
import string
from contextlib import closing
from itertools import permutations

from helper import PIPE_SEP, make_targets, dict_dir, attach_spec, supported_langs
import scoring


def collect(conn, lang, fresh=False):
    (from_lang, to_lang) = lang.split("-")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS all_trans(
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
    if not fresh:
        # Unindexed full scan; skipped when the table is known to be empty.
        conn.execute(
            """
            DELETE FROM all_trans
            WHERE from_lang = ? AND to_lang = ?
        """,
            [from_lang, to_lang],
        )
    conn.execute(
        """
        INSERT INTO all_trans
        SELECT ?, ?, lexentry, sense_num, coalesce(sense, ''),
            written_rep, trans, from_importance, to_importance
        FROM processed.translation
    """,
        [from_lang, to_lang],
    )


def collect_all(**kwargs):
    """Collect every processed pair into a fresh all_trans in one process.

    Replaces a Makefile shell loop of 650 `infer-collect` runs: one interpreter
    start instead of 650, no per-pair DELETE scan over the growing table, and a
    missing processed pair aborts the build instead of being swallowed by the
    loop's exit status.
    """
    with closing(sqlite3.connect(f"{dict_dir()}/infer.sqlite3")) as conn:
        conn.execute("DROP TABLE IF EXISTS all_trans")
        for from_lang, to_lang in permutations(supported_langs, 2):
            path = f"{dict_dir()}/processed/{from_lang}-{to_lang}.sqlite3"
            if not os.path.exists(path):
                raise SystemExit(f"No {path}; build the processed pairs first.")
            conn.execute("ATTACH DATABASE ? AS processed", [path])
            collect(conn, f"{from_lang}-{to_lang}", fresh=True)
            conn.commit()
            conn.execute("DETACH DATABASE processed")


class AggByScore:
    def __init__(self):
        self.trans_list = []

    def step(self, trans, score):
        self.trans_list.append((trans, score))

    def finalize(self):
        result = []
        min_score = 0
        trans_list = sorted(self.trans_list, key=lambda x: -x[1])
        for trans, score in trans_list:
            if score >= min_score:
                result.append(trans)
            else:
                break
            min_score += scoring.AGG_SCORE_STEP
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


def do(lang, sql, **kwargs):
    (from_lang, _) = lang.split("-")
    targets = [
        ("collect", collect),
    ]

    make_targets(
        lang,
        in_path="processed",
        out_path="infer.sqlite3",
        targets=targets,
        attach=[attach_spec("processed", from_lang, "lang")],
        sql=sql,
        vacuum=False,
    )
