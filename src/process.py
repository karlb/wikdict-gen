import re
from collections import defaultdict

from helper import make_targets, attach_spec, PIPE_SEP
from languages import language_codes3
import parse

sense_num_re = re.compile(r"(\d+)(\w)?")


INFLECTION_TABLES = {
    "de": """
        INSERT INTO inflection_table (pos, rank, mood, number, person, tense, voice) VALUES
            ('verb', 1, 'IndicativeMood', 'Singular', 'First', 'Present', 'ActiveVoice'),
            -- ('verb', 2, 'IndicativeMood', 'Singular', 'Second', 'Present', 'ActiveVoice'),
            -- ('verb', 3, 'IndicativeMood', 'Singular', 'Third', 'Present', 'ActiveVoice'),
            ('verb', 4, 'IndicativeMood', 'Singular', 'First', 'Past', 'ActiveVoice'),
            -- ('verb', 5, 'SubjunctiveMood', 'Singular', 'First', 'Past', 'ActiveVoice'),
            -- ('verb', 6, 'ImperativeMood', 'Singular', 'Second', 'Present', 'ActiveVoice'),
            -- ('verb', 7, 'ImperativeMood', 'Plural', 'Second', 'Present', 'ActiveVoice'),
            ('verb', 8, 'IndicativeMood', 'Singular', 'First', 'Perfect', 'ActiveVoice');
        INSERT INTO inflection_table (pos, rank, number, "case") VALUES
            ('noun', 1, 'Singular', 'Nominative'),
            ('noun', 2, 'Plural', 'Nominative');
    """,
    "en": """
        INSERT INTO inflection_table (pos, rank, mood, number, person, tense) VALUES
            -- ('verb', 1, NULL, 'Singular', 'Third', 'Present'),
            -- ('verb', 2, 'Participle', NULL, NULL, 'Present'),
            ('verb', 3, NULL, NULL, NULL, 'Past'),
            ('verb', 4, 'Participle', NULL , NULL, 'Past');
    """,
    "sv": """
        INSERT INTO inflection_table (pos, rank, mood, tense, voice, tense_name) VALUES
            ('verb', 1, 'IndicativeMood', 'Present', 'ActiveVoice', 'Presens'),
            ('verb', 2, 'IndicativeMood', 'Past', 'ActiveVoice', 'Preteritum'),
            -- The supinum has different moods. I don't understand why.
            ('verb', 3, 'PastParticiple', 'Supine', 'ActiveVoice', 'Supinum'),
            ('verb', 3, NULL, 'Supine', 'ActiveVoice', 'Supinum');
            -- ('verb', 4, 'ImperativeMood', NULL, 'ActiveVoice', 'Imperativ');
        INSERT INTO inflection_table (pos, rank, number, "case", definiteness) VALUES
            ('noun', 1, 'Singular', 'Nominative', 'Definite'),
            ('noun', 2, 'Plural', 'Nominative', 'Definite');
    """,
}


def parse_sense_num(c):
    if not c:
        return None
    match = sense_num_re.match(c)
    if not match:
        # A senseNumber without a leading digit (e.g. "IV") flows straight from
        # the dump. Degrade to a NULL sense_num -- the same state an empty value
        # already yields -- instead of aborting the whole pair build from a UDF.
        return None
    normalized_sense_num = "{:02d}".format(int(match.group(1)))
    if match.group(2):
        normalized_sense_num += match.group(2)
    return normalized_sense_num


def parse_sense(sense, lang):
    if sense is None:
        return None
    sense = sense.strip()
    if sense == "":
        return None

    sense = parse.remove_sense_refs(sense, lang)
    sense = parse.clean_wiki_syntax(sense)
    sense = parse.html_parser.parse(sense)

    # do this after syntax cleanup to make matches easier
    if parse.is_dummy_sense(sense, lang):
        return None

    return sense


# Where entry gender comes from: usually the lexical entry, but Swedish puts it
# on the inflected forms.
GENDER_SQL = defaultdict(
    lambda: "SELECT lexentry, gender FROM raw.gender",
    {"sv": "SELECT DISTINCT lexentry, gender FROM raw.form"},
)


def make_entry(conn, lang):
    conn.executescript(
        f"""
        DROP TABLE IF EXISTS main.gender;
        CREATE TABLE main.gender AS {GENDER_SQL[lang]};

        DROP TABLE IF EXISTS main.entry;
        CREATE TABLE entry AS
        -- Pick a single, deterministic part_of_speech when a lexentry has several
        -- (the GROUP BY below would otherwise return an arbitrary one). Prefer any
        -- "real" POS over abbreviation/letter, with alphabetical min() as the final
        -- tiebreak; fall back to those only if they're all there is.
        SELECT lexentry, vocable, written_rep,
            COALESCE(
                min(CASE WHEN part_of_speech NOT IN ('abbreviation', 'letter')
                         THEN part_of_speech END),
                min(part_of_speech)
            ) AS part_of_speech, gender, pronun_list
        FROM raw.entry
            LEFT JOIN raw.pos USING (lexentry)
            LEFT JOIN (
                SELECT lexentry,
                    CASE
                        WHEN min(gender) == max(gender) THEN gender
                    END AS gender
                FROM main.gender
                GROUP BY lexentry
            ) USING (lexentry)
            -- Aggregated per lexentry before joining: joined raw, each IPA would
            -- repeat once per POS row.
            LEFT JOIN (
                SELECT lexentry, group_concat(pronun, '{PIPE_SEP}') AS pronun_list
                FROM raw.pronun
                GROUP BY lexentry
            ) USING (lexentry)
        -- Actually, I only want to group by lexentry. But by combinding this
        -- grouping with a unique index, we'll get an error if the result is
        -- ambiguous.
        -- TODO: enable this check and resolve the problems
        --GROUP BY 1, 2, 3,4;
        GROUP BY lexentry;
        CREATE UNIQUE INDEX entry_pkey ON entry(lexentry);
        -- For wdweb's search_index, which looks up entries by written_rep.
        CREATE INDEX entry_written_rep_idx ON entry(written_rep);
    """
    )


def make_form(conn, lang):
    conn.create_function(
        "clean_wiki_syntax", 1, parse.clean_wiki_syntax, deterministic=True
    )
    conn.create_function("clean_html", 1, parse.html_parser.parse, deterministic=True)
    conn.create_function(
        "clean_inflection", 1, parse.make_inflection_cleaner(lang), deterministic=True
    )
    conn.executescript(
        """
        DROP TABLE IF EXISTS main.form;
        CREATE TABLE form AS
        SELECT *,
            clean_inflection(other_written_full) AS other_written
        FROM (
            SELECT lexentry,
                clean_wiki_syntax(clean_html(other_written)) AS other_written_full,
                form.pos, c.rank, form.number,
                form.mood, form.person, form.tense, form.voice,
                form."case", form.definiteness, inflection
            FROM raw.form
                LEFT JOIN inflection_table c ON (
                    form.pos IS c.pos
                    AND form.number IS c.number
                    AND form.mood IS c.mood
                    AND form.person IS c.person
                    AND form.tense IS c.tense
                    AND form.voice IS c.voice
                    AND form."case" IS c."case"
                    AND form.definiteness IS c.definiteness
                )
        );
        CREATE INDEX form_lexentry_idx ON form(lexentry);  -- TODO make uniqe on rank?
    """
    )


def make_importance(conn, lang):
    conn.executescript(
        """
        DROP TABLE IF EXISTS main.importance;
        -- raw.importance is one row per vocable (the SPARQL query GROUPs BY it);
        -- the unique index below guards that assumption.
        CREATE TABLE importance AS
        SELECT vocable, score
        FROM raw.importance
        WHERE substr(vocable, 0, 4) = '%(lang3)s';

        -- When searching in two languages, the more popular one will have
        -- the higher importance scores for words. To show at least some
        -- results from the less poplular language, we normalize the scores
        -- for the typeahead and similar features
        DROP TABLE IF EXISTS main.rel_importance;
        CREATE TABLE rel_importance AS
        SELECT vocable, score, score / high_score AS rel_score
        FROM importance, (
            SELECT avg(score) AS high_score
            FROM (
                SELECT * FROM importance
                ORDER BY score DESC LIMIT 10000
            )
        );
        CREATE UNIQUE INDEX imp_unique_vocable ON importance(vocable);
        CREATE UNIQUE INDEX rel_imp_unique_vocable ON rel_importance(vocable);

        -- Importance is keyed by vocable (the page), but several consumers only
        -- have the written representation to look up by (a translation target,
        -- an inferred from-word, a spellfix term). Map importance onto the real
        -- written_rep via the vocable->written_rep mapping that already exists in
        -- raw.entry, instead of reconstructing it from the vocable URL. The old
        -- written_rep_guess (`replace(substr(vocable, 5), '_', ' ')`) silently
        -- dropped every row whose page title didn't match the canonical form --
        -- any case difference, and every multi-word entry, since the URL keeps
        -- the '_'. A written_rep can map to several vocables; keep the most
        -- important one.
        DROP TABLE IF EXISTS main.rep_importance;
        CREATE TABLE rep_importance AS
        SELECT written_rep, max(rel_score) AS rel_score
        FROM raw.entry JOIN rel_importance USING (vocable)
        WHERE written_rep IS NOT NULL
        GROUP BY written_rep;
        CREATE UNIQUE INDEX rep_imp_unique_rep ON rep_importance(written_rep);
    """
        % dict(lang3=language_codes3[lang])
    )


def make_translation(conn, lang):
    (from_lang, to_lang) = lang.split("-")

    def parse_sense_with_lang(x):
        return parse_sense(x, from_lang)

    def clean_translation(x):
        return parse.clean_translation(x, from_lang, to_lang)

    conn.create_function("parse_sense_num", 1, parse_sense_num, deterministic=True)
    conn.create_function("parse_sense", 1, parse_sense_with_lang, deterministic=True)
    conn.create_function("clean_translation", 1, clean_translation, deterministic=True)
    # zh.wiktionary's 釋義 pages link each word of a Russian phrase separately,
    # so dbnary emits one "translation" per word (в, и, на). Keep only entries
    # with a single Russian word.
    junk_filter = ""
    if lang == "zh-ru":
        junk_filter = """
        WHERE lexentry NOT IN (
            SELECT lexentry FROM raw.translation
            WHERE lexentry GLOB '*__釋義__*'
            GROUP BY lexentry HAVING count(*) > 1
        )"""
    source = "raw.translation"
    if from_lang == "bg":
        # bg.wiktionary lists synonyms in one translation ("soil, earth").
        source = "raw_trans"
        rows = conn.execute("SELECT * FROM raw.translation").fetchall()
        conn.execute(
            f"CREATE TEMPORARY TABLE {source} AS SELECT * FROM raw.translation WHERE 0"
        )
        conn.executemany(
            f"INSERT INTO {source} VALUES (?, ?, ?, ?)",
            # Unescape first: "&#768;" contains ';'.
            ((lex, sn, sense, part.strip())
             for lex, sn, sense, trans in rows
             for part in re.split("[,;]", parse.html_parser.parse(trans))),
        )
    conn.executescript(
        f"""
        CREATE TEMPORARY TABLE t AS
        SELECT lexentry,
            parse_sense_num(sense_num) AS sense_num,
            parse_sense(sense) AS sense,
            lang.entry.written_rep AS written_rep,
            clean AS trans,
            coalesce(to_imp.rel_score, 0.001) AS to_importance,
            -- Abbreviations have no importance row; don't drop their translations.
            coalesce(from_imp.rel_score, 0.001) AS from_importance
        FROM (SELECT *, clean_translation(trans) AS clean FROM {source})
            JOIN lang.entry USING (lexentry)
            LEFT JOIN lang.rel_importance from_imp USING (vocable)
            LEFT JOIN other_lang.rep_importance to_imp ON (clean = to_imp.written_rep)
        {junk_filter}
    """
    )
    # The outer query removes duplicates in the case of different lexentries
    # with the same translation and sense. E.g. for transitive and intransitive
    # variants of a vocable which both map to the same translation.
    conn.executescript(
        """
        DROP TABLE IF EXISTS main.translation;
        CREATE TABLE translation AS
        SELECT min(lexentry) AS lexentry, sense_num, sense, written_rep, trans,
            max(from_importance) AS from_importance, max(to_importance) AS to_importance
        FROM t
        WHERE trans != ''
        GROUP BY sense_num, sense, written_rep, trans;
    """
    )


def make_inflection_table(conn, lang):
    conn.executescript(
        """
        DROP TABLE IF EXISTS inflection_table;
        CREATE TABLE inflection_table(
            pos, rank, number,
            mood, person, tense, voice, tense_name,
            "case", definiteness);
    """
    )

    if lang in INFLECTION_TABLES:
        conn.executescript(INFLECTION_TABLES[lang])


def do(lang, only, sql, **kwargs):
    if "-" not in lang:
        targets = [
            ("entry", make_entry),
            ("inflection_table", make_inflection_table),
            ("form", make_form),
            ("importance", make_importance),
        ]
        attach = []
    else:
        (from_lang, to_lang) = lang.split("-")
        targets = [
            ("translation", make_translation),
        ]
        attach = [
            attach_spec("processed", from_lang, "lang"),
            attach_spec("processed", to_lang, "other_lang"),
        ]

    make_targets(
        lang,
        in_path="raw",
        out_path="processed",
        targets=targets,
        attach=attach,
        only=only,
        sql=sql,
    )
