-- Scoring constants (the dollar-brace placeholders below) are the single source
-- of truth in src/scoring.py, substituted here by infer.py:render_sql() (plain
-- SQL can't import Python). Do not hardcode scores in this file.

-- all_trans is filled by infer.py:collect(). Without this index, each of the two
-- self-joins below builds its own throwaway automatic index over the full table.
CREATE INDEX IF NOT EXISTS all_trans_idx
    ON all_trans(from_vocable, from_lang, to_lang);

DROP VIEW IF EXISTS backlink_full;
CREATE VIEW backlink_full AS
SELECT trans.from_lang, trans.to_lang,
    trans.from_vocable AS from_vocable, trans.to_vocable AS to_vocable,
    trans.sense AS trans_sense, back.sense AS back_sense,
    count(CASE WHEN back.to_vocable = trans.from_vocable THEN 1 END) AS good_backlinks,
    count(back.from_vocable) AS all_backlinks
FROM all_trans trans
    JOIN all_trans back ON (
        trans.from_lang = back.to_lang AND
        trans.to_lang = back.from_lang AND
        trans.to_vocable = back.from_vocable
    )
GROUP BY trans.from_lang, trans.to_lang, trans.from_vocable, trans.to_vocable,
    trans.sense, back.sense;


DROP TABLE IF EXISTS backlink_score;
CREATE TABLE backlink_score AS
SELECT from_lang, to_lang, from_vocable, to_vocable, back_sense,
    max(cast(good_backlinks AS float) / all_backlinks) AS backlink_score
FROM backlink_full
GROUP BY from_lang, to_lang, from_vocable, to_vocable, back_sense;


DROP VIEW IF EXISTS direct;
CREATE VIEW direct AS
SELECT from_lang, to_lang, 'direct' AS source,
    null AS source_detail,
    from_vocable, to_vocable,
    lexentry, sense_num, sense,
    ${direct_score} AS score,
    from_importance, to_importance
FROM all_trans;


DROP VIEW IF EXISTS direct_reverse;
CREATE VIEW direct_reverse AS
SELECT to_lang AS from_lang, from_lang AS to_lang, 'direct_reverse' AS source,
    null AS source_detail,
    to_vocable AS from_vocable, from_vocable AS to_vocable,
    null AS lexentry, null AS sense_num, null AS sense,
    ${reverse_score} AS score,
    from_importance, to_importance
FROM all_trans;


-- Direct rows plus the pivot-inferred (source = 'indirect') rows. The indirect
-- query is inlined: a separate `indirect` table only duplicated these rows
-- (~12 GB). Query them here instead (indexed): WHERE source = 'indirect'.
DROP TABLE IF EXISTS indirect;  -- left over by older builds
DROP TABLE IF EXISTS with_lexentry;
CREATE TABLE with_lexentry AS
SELECT * FROM direct
UNION ALL
SELECT t1.from_lang, t2.to_lang, 'indirect' AS source,
    t1.to_lang || CASE
            WHEN backlink_score = 1 THEN '+'
            WHEN backlink_score < 1 THEN '-'
            ELSE ''
        END || ':' || t1.to_vocable AS source_detail,
    t1.from_vocable, t2.to_vocable,
    t1.lexentry, t1.sense_num, t1.sense,
    max(round(coalesce(max(backlink_score), 0) * ${indirect_mult}, 1), ${indirect_floor})
        AS score,
    t1.from_importance, t2.to_importance
FROM all_trans t1
    JOIN all_trans t2 ON (
        t1.to_lang = t2.from_lang AND
        t1.to_vocable = t2.from_vocable
    )
    LEFT JOIN backlink_score backlink ON (
        -- When the intermediate language has a sense with a translation
        -- back to the original word, then translations of this sense to
        -- the target language are much better.
        backlink.from_lang = t1.from_lang AND
        backlink.to_lang = t1.to_lang AND
        backlink.from_vocable = t1.from_vocable AND
        backlink.to_vocable = t1.to_vocable AND
        backlink.back_sense = t2.sense
    )
-- Self-pairs (A->pivot->A) are never read downstream -- every consumer queries
-- cross-language permutation pairs -- so they were pure dead weight (~5% of `infer`).
-- Left commented historically as a debugging aid (round-trips are handy to inspect);
-- enabled to drop them.
WHERE t1.from_lang != t2.to_lang
GROUP BY t1.from_lang, t2.to_lang, t1.from_vocable, t2.to_vocable, t1.to_lang,
    t1.lexentry, t1.sense_num, t1.sense;
CREATE INDEX w_lex_idx  ON with_lexentry(from_lang, to_lang, from_vocable, to_vocable);


-- Sibling: a pivot sense lists both a:w and b:t. Scored like a backlink, by w's
-- share of the sense's a-translations: a backlink is a sibling plus the a->pivot leg.
-- So each pivot language counts once, at the higher of its path and sibling scores.
-- A 'sibling' row adds that excess to a (group, target) a path already reaches.
DROP TABLE IF EXISTS sibling;
CREATE TEMP TABLE share AS
SELECT from_lang, from_vocable, sense, to_lang, to_vocable,
    1.0 * count(*) / sum(count(*)) OVER (
        PARTITION BY from_lang, from_vocable, sense, to_lang) AS share
FROM all_trans
GROUP BY from_lang, from_vocable, sense, to_lang, to_vocable;
CREATE TABLE sibling AS
SELECT x.to_lang AS from_lang, y.to_lang, x.to_vocable AS from_vocable,
    y.to_vocable, x.from_lang AS pivot,
    round(max(x.share) * ${indirect_mult}, 1) AS score
FROM share x JOIN share y USING (from_lang, from_vocable, sense)
WHERE x.to_lang != y.to_lang
GROUP BY 1, 2, 3, 4, 5;
DROP TABLE share;
CREATE INDEX sibling_idx ON sibling(from_lang, to_lang, from_vocable, to_vocable);
INSERT INTO with_lexentry
SELECT l.from_lang, l.to_lang, 'sibling', s.pivot, l.from_vocable, l.to_vocable,
    l.lexentry, l.sense_num, l.sense,
    round(s.score - coalesce(max(CASE WHEN substr(l.source_detail, 1, 2) = s.pivot
        THEN l.score END), 0), 1) AS excess,
    max(l.from_importance), max(l.to_importance)
FROM with_lexentry l
    JOIN sibling s USING (from_lang, to_lang, from_vocable, to_vocable)
WHERE l.source = 'indirect'
GROUP BY l.from_lang, l.to_lang, l.from_vocable, l.to_vocable, l.lexentry,
    l.sense_num, l.sense, s.pivot
HAVING excess > 0;
DROP TABLE sibling;


DROP VIEW IF EXISTS all_inputs;
CREATE VIEW all_inputs AS
SELECT *
FROM with_lexentry
UNION ALL
SELECT * FROM (
    SELECT * FROM direct_reverse r
    -- Only keep translations with lexentry if translations both with and
    -- without lexentry are available.
    WHERE NOT EXISTS (
        SELECT 1
        FROM with_lexentry l
        WHERE (l.from_lang, l.to_lang, l.from_vocable, l.to_vocable) =
            (r.from_lang, r.to_lang, r.from_vocable, r.to_vocable)
    )
);


DROP TABLE IF EXISTS infer;
CREATE TABLE infer AS
SELECT from_lang, to_lang, lexentry, sense_num, nullif(sense, '') AS sense,
    from_vocable, to_vocable,
    sum(score) AS score,
    -- importance is a property of the word, but process.py computes it per pivot
    -- edge and falls back to 0.001 when the fuzzy written_rep match misses, so the
    -- same target can carry different values on different paths. Keeping it in the
    -- GROUP BY split those paths into separate rows whose scores were never summed,
    -- silently breaking "corroboration = sum" (scoring.py). max() collapses them
    -- (preferring the real score over the 0.001 fallback, as process.py does).
    max(from_importance) AS from_importance, max(to_importance) AS to_importance
FROM all_inputs
GROUP BY from_lang, to_lang, lexentry, sense_num, sense,
    from_vocable, to_vocable;
-- One row per group now holds by construction, so the integrity guard the original
-- TODO wanted can be armed -- including sense_num, which legitimately splits rows
-- (e.g. de->sv Hulda sense 01 vs 02).
CREATE UNIQUE INDEX infer_pkey ON infer(from_lang, to_lang, lexentry, sense_num,
    sense, from_vocable, to_vocable);
CREATE INDEX infer_from_to_idx ON infer(from_lang, to_lang);


-- Reverse-edge corroboration. A stated B->A edge (the target reverse-translates to the
-- source) is strong, precision-safe evidence for A->B -- a human-curated translation of
-- the target back to the source. The forward model never used it: direct_reverse scores
-- only REVERSE_SCORE and all_inputs drops it whenever any forward row exists, so correct
-- near-threshold gap-fills that round-trip went unrewarded. Add a flat bonus to every
-- infer row whose target carries a reverse edge (the b->a direct rows live in
-- with_lexentry, indexed). The is_good "lexentry IS NOT NULL" gate (generic.py) confines
-- the lift to forward rows; reverse-only (null-lexentry) edges are boosted but stay
-- non-good, as today. Measured precision-safe (gold P unchanged, gehen probes green);
-- see scoring.REVERSE_CORROBORATION and notes/suggestions/inference-improvement-ideas.md.
UPDATE infer SET score = score + ${reverse_corrob}
WHERE EXISTS (
    SELECT 1 FROM with_lexentry r
    WHERE r.source = 'direct'
      AND r.from_lang = infer.to_lang AND r.to_lang = infer.from_lang
      AND r.from_vocable = infer.to_vocable AND r.to_vocable = infer.from_vocable
);


-- Show the stressed form of targets that infer.py:merge_stress keyed on the
-- plain one.
UPDATE infer SET to_vocable = (
    SELECT stressed FROM stressed s
    WHERE s.lang = infer.to_lang AND s.plain = infer.to_vocable
)
WHERE (to_lang, to_vocable) IN (SELECT lang, plain FROM stressed);


DROP TABLE IF EXISTS infer_grouped;
CREATE TABLE infer_grouped AS
SELECT from_lang, to_lang, lexentry, sense_num, sense,
    from_vocable, agg_by_score(to_vocable, score) AS trans_list,
    max(score) AS score,
    from_importance, to_importance
FROM infer
GROUP BY from_lang, to_lang, lexentry, sense_num, sense, from_vocable;
-- generic.py reads infer_grouped one pair at a time; without this index every
-- pair build full-scans the whole table.
CREATE INDEX infer_grouped_pair_idx ON infer_grouped(from_lang, to_lang);
