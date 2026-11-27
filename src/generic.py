from helper import make_targets, dict_dir, attach_spec, PIPE_SEP
from infer import AggByScore
import scoring


def translation(conn, lang):
    conn.execute("DROP TABLE IF EXISTS main.translation")
    conn.execute(
        f"""
        CREATE TABLE translation AS
        WITH lang_trans AS (
            SELECT lexentry, sense_num, sense,
                from_vocable AS written_rep, trans_list, score,
                score >= {scoring.IS_GOOD_THRESHOLD} AND lexentry IS NOT NULL AS is_good,
                from_importance * to_importance AS importance
            FROM infer.infer_grouped
            WHERE from_lang = ? AND to_lang = ?
        )
        SELECT lang_trans.*
        FROM lang_trans
        WHERE (
            -- Keep if it's good, or if the vocable has no good translation and
            -- it scores at least FALLBACK_MIN_SCORE.
            is_good OR score >= {scoring.FALLBACK_MIN_SCORE} AND written_rep NOT IN (
                SELECT written_rep
                FROM lang_trans
                WHERE is_good
            )
          )
    """,
        lang.split("-"),
    )
    conn.executescript(
        f"""
        DROP VIEW IF EXISTS main.translation_grouped;
        CREATE VIEW translation_grouped AS
        SELECT lexentry, written_rep, min(sense_num) AS min_sense_num,
            group_concat(sense, '{PIPE_SEP}') AS sense_list,
            trans_list, max(score) AS score, max(importance) AS importance
        FROM (
            -- force order in group_concat
            SELECT *
            FROM translation
            ORDER BY lexentry, written_rep, trans_list, sense_num, score DESC
        )
        GROUP BY lexentry, written_rep, trans_list
    """
    )


def simple_translation(conn, lang):
    from_lang, to_lang = lang.split("-")
    conn.create_aggregate("agg_by_score", 2, AggByScore)
    conn.execute("""DROP TABLE IF EXISTS simple_translation""")
    conn.execute(
        f"""
        CREATE TABLE simple_translation AS
        SELECT from_vocable AS written_rep,
            agg_by_score(to_vocable, max_score) AS trans_list,
            max(max_score) AS max_score,
            ri.rel_score AS rel_importance
        FROM (
            SELECT from_vocable, to_vocable, max(score) AS max_score
            FROM infer
            WHERE (from_lang, to_lang) = ('{from_lang}', '{to_lang}')  -- interpolate langs for perf reasons
            GROUP BY from_vocable, to_vocable
            HAVING max(score) >= {scoring.FALLBACK_MIN_SCORE}
            ORDER BY from_vocable, coalesce(min(sense_num), '999'), max(score) DESC
        ) LEFT JOIN lang.rep_importance ri ON (from_vocable = ri.written_rep)
        GROUP BY from_vocable
        """
    )


def do(lang, sql, only, **kwargs):
    assert "-" in lang, "No generic processing step for single lang"
    from_lang, _ = lang.split("-")
    targets = [
        ("translation", translation),
        ("simple_translation", simple_translation),
    ]

    make_targets(
        lang,
        in_path="processed",
        out_path="generic",
        targets=targets,
        attach=[
            "'%s/infer.sqlite3' AS infer" % dict_dir(),
            attach_spec("processed", from_lang, "lang"),
        ],
        sql=sql,
        only=only,
    )
