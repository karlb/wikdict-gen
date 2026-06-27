# Stand-alone task prompt: sense-tightened backlink validation

> **OUTCOME (2026-06-27): Step 0 was run; the gate FAILED — do not implement.**
> Tightening demotes **0 / 32** confirmed-bad FPs and wrongly demotes **1 / 633**
> correct gap-fills. It is a no-op even on sense-model pivots, because the `+` credit
> already requires a gloss-string match (`back_sense = t2.sense`) and a matched gloss
> almost always sits within one pivot lexentry — so lexentry-coupling is redundant. The
> real sense-model FPs (`bedauern→sörja` via `fr+:regretter`) are within-lexentry
> polysemy leaks no pivot-identity signal can touch. Full results and the related
> approaches that were tried instead (all hit a retention cliff; reverse edge is a recall
> lever) are in `inference-improvement-ideas.md` → "Tested — empirical results". The
> prompt below is kept as the record of what was tested.

*Self-contained: a fresh session with repo access can execute this end-to-end. Copy
everything below the line as the task.*

---

## Context

You are working on **WikDict-gen** (`/home/karl/code/github/wikdict-gen`), a Python
pipeline that infers bilingual translations from dbnary (Wiktionary) data. Translations
between languages with no directly-stated edge are inferred through **pivot languages**:
`A → pivot → B`. The scoring lives in `src/scoring.py` (constants) and `src/infer.sql`
(logic, with the constants substituted in by `src/infer.py:render_sql()`).

A pivot path's strength is its **backlink score**: for the pivot word, the fraction of
its back-translations into the source language that point at the original source word.
`backlink_score = 1` (the `+` marker in `source_detail`) means the pivot sense
round-trips exactly to the source word.

## The problem this task targets

The recurring false positive is a **sense leak through a polysemous pivot**, e.g.
`gehen → åka` (German "walk" wrongly reaching Swedish "go by vehicle") via `en+:go`,
`champ → Weide` via `en+:field`, `tribu → Volk` via `en+:tribe`. In every case the
pivot round-trips *perfectly* (`+`), and the **same pivot word also carries the correct
target** at a much higher score (`gehen→gå` 172.5 vs `gehen→åka` 20.6). So backlink
strength does not discriminate; the pivot **sense** must.

The model's only sense coupling today is a fragile gloss-string match in `src/infer.sql`
(the `indirect` table's LEFT JOIN onto `backlink_score`, condition
`backlink.back_sense = t2.sense`). When pivot glosses are empty, generic, or shared, it
fails to separate senses.

## Hypothesis (idea #1)

Couple the backlink to the **specific pivot entry/sense that produces the output edge**:
require that the same pivot `lexentry` (and, where present, `sense_num`) that
forward-translates to the target `B` (the `t2` edge) is also the one that round-trips to
the source `A`. Then a travel-sense pivot edge can no longer borrow a walk-sense
round-trip. This re-weights existing edges only (no new edges, no fan-out penalty), is
same-pivot-language (the comparison is always well-typed), and is measurable on the
existing harness.

## ⚠️ Known risk — DO STEP 0 FIRST

A prior data dig found this is **only partially viable**, because pivot editions split
into two models:

- **Gloss-model editions (English and others):** one verb lexentry
  (`eng/go__Verb__1`) holds *all* verb senses, and `sense_num` is **NULL** on every
  translation edge. A `sense_num` equality join would be `NULL = NULL` (false in SQL) →
  it would **zero the backlink of every gloss-model pivot** (catastrophic recall loss).
  And the gloss already *legitimately* conflates the senses: en→sv `go→åka` and en→de
  `go→gehen` both carry the gloss **"to move through space"**. Tightening cannot fix
  these.
- **Sense-model editions (fr/de/pl, partly es):** these carry real `sense_num` and
  `lexentry` granularity, so tightening *can* discriminate here.

`åka`/`champ→Weide`/`tribu→Volk` are English-pivot cases this idea **cannot** touch.
So the value depends entirely on how many *measured* FPs route through sense-model
pivots. Measure before you build.

## Step 0 — feasibility gate (no rebuild; ~minutes)

Goal: estimate, on the existing `dictionaries/infer.sqlite3`, how many of the
known-false-positive rows the tightening would demote, versus how many *correct*
gap-fills it would wrongly demote.

1. Use `.venv/bin/python` (the `uv` cache is read-only under the sandbox, so `uv run`
   and `make` fail). The false-positive list is
   `precision_gold.confirmed_bad()` (32 high-confidence rows); the labelled gold is
   `src/tests/data/precision_gold.tsv` (633 correct / 62 incorrect).
2. For each confirmed-bad `(a,b,from_vocable,to_vocable)` and for a matched sample of
   **correct** gold gap-fills, find the contributing `indirect` pivot path(s) and
   determine, per pivot, whether the pivot's **back-edge** (pivot→`a`, landing on
   `from_vocable`) and **forward-edge** `t2` (pivot→`b`, landing on `to_vocable`) share
   the same pivot `lexentry` **and** a non-NULL matching `sense_num`. Join against
   `processed/<pivot>-<a>.sqlite3` and `processed/<pivot>-<b>.sqlite3` (table
   `translation`, columns `lexentry, sense_num, written_rep, trans`). The pivot word and
   `±` marker are parseable from `infer.source_details` (e.g. `en+:go`).
3. Report, separately for the **confirmed-bad** set and the **correct** set:
   - share whose carrying pivots are **gloss-model** (NULL sense_num) → tightening is a
     no-op or, if you required sense_num, would *zero* them;
   - share where tightening would **change** the backlink credit (i.e. the back-edge and
     `t2` differ in lexentry/sense_num).

**Decision rule:** proceed to Step 1 only if tightening would demote a materially larger
share of confirmed-bad than of correct gap-fills, with negligible collateral on
gloss-model pivots. If the gate fails (the dig predicts it largely will), **stop** and
record the numbers in `notes/suggestions/inference-improvement-ideas.md`; consider the
recall-oriented ideas (#2–#4 there) instead.

## Step 1 — implement (only if the gate passes)

Edit `src/infer.sql`. Carry the pivot identity through the backlink machinery and use it
in the join. Sketch (verify against the current file — line numbers drift):

- In `backlink_full`, also select the back-edge's pivot identity:
  `back.lexentry AS back_lexentry, back.sense_num AS back_sense_num`, and add them to the
  `GROUP BY`.
- In `backlink_score`, carry those columns through (group by them alongside the existing
  keys).
- In the `indirect` table's LEFT JOIN onto `backlink_score`, **augment** (do not blindly
  replace) the existing `backlink.back_sense = t2.sense` condition with a pivot-identity
  match:
  `backlink.back_lexentry = t2.lexentry` and, guarded for NULLs,
  `(t2.sense_num IS NULL OR backlink.back_sense_num IS NOT DISTINCT FROM t2.sense_num)`.
  The NULL guard is essential: it must **fall back to current behavior for gloss-model
  pivots** (NULL sense_num) rather than zeroing them.
- No `scoring.py` constant changes are needed (this is structural, not a weight change).

A/B at least two variants: (a) `lexentry`-only coupling; (b) `lexentry` + NULL-guarded
`sense_num`. Keep the change minimal and the SQL readable, matching the surrounding
style.

## Step 2 — rebuild the `infer` step (5-language subset)

The pyoxigraph store and `processed/*` are already built; a scoring/`infer.sql` change
needs only the `infer` step re-run (no store reload, no SPARQL, no reprocess). de/en/fr/
it/sv cover every gold pair, `DEFAULT_EVAL_PAIRS`, and the `gehen→åka` probe.

```fish
set SUB $TMPDIR/wd-sub; mkdir -p $SUB
ln -s /home/karl/code/github/wikdict-gen/dictionaries/processed $SUB/processed
set -x WIKDICT_DICT_DIR $SUB
for a in de en fr it sv
  for b in de en fr it sv
    test $a != $b; and .venv/bin/python src/run.py infer-collect $a-$b
  end
end
.venv/bin/python src/run.py infer        # ~5 min, ~4 GB; rebuild per variant
```

## Step 3 — evaluate

```fish
.venv/bin/python src/run.py evaluate              # combined F0.5 + probes
.venv/bin/python src/run.py evaluate --sweep      # threshold sweep
```

Caveats: the subset has only 3 pivots/pair vs production's 24, so **absolute** numbers
are far below production (subset F0.5 ≈ 0.24 vs prod 0.450) — use it for **relative**
A/B and the probes, not absolute targets. `evaluate.build_pred` reconstructs scores from
`with_lexentry`, so it sees changes to the `indirect`/`backlink` logic (this change) but
is blind to changes in the final `infer`-table aggregation.

## Ship criterion

Adopt the change only if, on the subset A/B:
- **combined F0.5 does not regress** (ideally improves);
- **probes stay green** — `gehen→gå` kept at ≥ threshold, `gehen→åka` absent (the
  `probe()` output `gå:P åka:F`);
- the 32 `confirmed_bad` guards do not grow, and ideally some sense-model-pivot FPs drop
  below 15;
- **retention ≥ ~0.95** — it must not drop correct gap-fills (this is the guardrail that
  caught the reverted fan-out penalty, which dropped 67 % of correct gap-fills).

Then run the relevant unit tests (`.venv/bin/python -m unittest discover -s src`,
especially `test_infer.py` / `test_results.py`). Report the before/after table and the
Step-0 feasibility numbers; do not commit unless asked.

## Key files

- `src/infer.sql` — backlink/indirect logic (the edit target)
- `src/scoring.py` — scoring constants (single source of truth)
- `src/infer.py` — `render_sql()`, `collect()`, `AggByScore`
- `src/evaluate.py`, `src/precision_gold.py` — the harness, gold, `confirmed_bad()`
- `src/tests/data/precision_gold.tsv` — labelled gap-fills
- `notes/suggestions/inference-improvement-ideas.md` — full analysis and the caveat
