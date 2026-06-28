# Stand-alone task prompt: ship the reverse-only recall headroom

> **OUTCOME (2026-06-27): Step 0 was run; the precision gate FAILED — do not implement.**
> A new 175-row gold (`src/tests/data/reverse_only_gold.tsv`, uniform sample across the 7
> gold pairs, labelled by an independent 3-lens LLM judge) measures reverse-**only**
> precision at **0.754** (132 correct / 43 incorrect) — materially below the ~0.91
> gap-fill precision and the ≳0.9 ship bar. Every pair is under 0.9 (best de-sv 0.880,
> worst de-fr/fr-it 0.680); even the high-confidence subset is only 0.871. The failure
> modes are exactly the predicted uncorroborated single-edge leaks: false friends
> (`mit→bila`, `ausstrahlen→radiera`), POS mismatches (`pellet→pelletera`, `final→final`),
> wrong-species (`Birkhuhn→western capercaillie`), and minor-sense/hyponym near-misses
> (`ausbessern→améliorer`, `micro→microspia`). **No cheap structural gate recovers a
> worthwhile high-precision subset:** a cognate gate (string-sim ≥ 0.8) reaches 0.90 but
> keeps only ~11% of the sample / ~12–27% of the population, and cognates are the
> *lowest* recall value (users can already guess `Antikommutator→anticommutator`); the
> B-side fan-out gate tops out at 0.873; only `cog≥0.85 ∧ fanout≤1` hits ~1.0, on 7% (13
> rows). Separately, the prompt's **design (a) is wrong**: giving a reverse-only row the
> target's B-side lexentry breaks `tei.py`'s INNER `JOIN prod_lang.entry USING (lexentry)`
> (lexentry is a *source*-side identity there), so those rows would silently drop out of
> TEI/Kobo/StarDict. The shipped **corroboration** change (reverse edge + a forward path,
> 98.6% precision) remains the safe, measured subset; the reverse-*only* tail is at the
> same data-imposed sense-granularity ceiling as the pivot-side FPs. Full numbers in
> `inference-improvement-ideas.md` → "Tested — reverse-ONLY precision". The prompt below
> is kept as the record of what was tested.

*Self-contained: a fresh session with repo access can execute this end-to-end. Copy
everything below the line as the task.*

---

## Context

You are working on **WikDict-gen** (`/home/karl/code/github/wikdict-gen`), a Python
pipeline that infers bilingual translations from dbnary (Wiktionary) data. A **gap-fill**
is an A→B translation with no directly-stated A→B edge — what inference exists to produce.

A prior session established (see `notes/suggestions/inference-improvement-ideas.md` →
"Tested — empirical results"): translation *precision* is at a data-imposed ceiling
(sense-tightening and four pivot-side penalties all failed), so **recall is the
frontier**, and the cleanest lever is the **reverse direct edge** — a stated **B→A** edge
(the target translates back to the source). dbnary is one-directional per editor, so the
Swedish edition often records `fotoalbum → Fotoalbum` while the German edition never
records the reverse and no pivot chain reproduces it.

**This task builds on the reverse-edge corroboration change, which is committed ONLY on
the local branch `reverse-edge-corroboration` (commit `1da08fa`) — NOT merged to `master`
and NOT pushed to origin.** A fresh session on `master` (or a fresh clone) will not have
it. Before starting: `git checkout reverse-edge-corroboration` (or merge it to `master`
first). The baseline it adds:
`scoring.REVERSE_CORROBORATION = 10` adds a bonus to an infer row whose target carries a
reverse edge (an `UPDATE` on `infer` in `infer.sql`). This is *corroboration* only — it
lifts gap-fills that **already had a forward path** (direct or pivot, so they carry a
lexentry). The `is_good` gate (`generic.py`: `score >= 15 AND lexentry IS NOT NULL`)
confines it to those forward rows. The full record of that change and its validation is in
`inference-improvement-ideas.md` → "IMPLEMENTED".

## The opportunity this task targets — reverse-ONLY gap-fills

A **reverse-only** gap-fill is one whose *only* evidence is the B→A edge: no A→B direct
edge **and** no pivot path. These are real, human-curated translations that are
**invisible in the A→B dictionary today**. Example de→sv reverse-only pairs (from a 5-lang
subset rebuild): `Fotoalbum→fotoalbum`, `besuchen→gästa`, `Otto Normalverbraucher→
medelsvensson`, `Haag→Haag` (The Hague) — each stated only as a sv→de edge.

**Size (measured on the subset):** for de→sv there are **28,289** reverse-only targets,
**+38 %** on top of the 73,911 currently is_good. Estimated held-out recall headroom per
pair (upper bound — see the caveat in the measurement step): de-sv +35 %, sv-de +37 %,
fr-de +19 %, en-sv +21 %, de-fr +17 %, fr-it +2 %.

## Why they cannot ship today — two blockers

1. **The `is_good` lexentry gate.** Reverse edges enter via the `direct_reverse` view in
   `infer.sql`, which sets `lexentry = NULL` (the underlying B→A edge has the *target's*
   B-side lexentry, e.g. `swe/fotoalbum__Substantiv__1`, not a source-side identity, so it
   is discarded). `is_good` requires `lexentry IS NOT NULL`, so these fail at **any** score.
2. **Score too low.** They sit at `REVERSE_SCORE (2) + REVERSE_CORROBORATION (10) = 12`,
   below the keep threshold of 15.

## ⚠️ Step 0 — measure reverse-only PRECISION first (gating; the catch)

The shipped corroboration is precision-safe because it was *measured*: 0/32 high-conf gold
FPs carry a reverse edge, and 98.6 % of reverse-confirmed labelled gap-fills are correct.
**But that measurement is on gap-fills that ALSO had a pivot path** — the reverse-*only*
population is **unmeasured**, and the gold barely covers it (it was mined from is_good
gap-fills, which reverse-only ones are not). A reverse-only edge has *no* corroboration:
you are trusting a single B→A statement. That is roughly as trustworthy as a direct edge
in the other direction (which we score 100), but the borderline-polysemy leaks the prior
dig found (`öffentlich→open`, `bend→buga`, `jägare→Flieger`) are exactly reverse edges in
a minor sense.

Do this before building:
1. Use `.venv/bin/python` (the `uv` cache is read-only under the sandbox, so `uv run`/
   `make` fail). Reverse-only de→sv targets = `infer` rows for a pair whose every row has
   `lexentry IS NULL` (only `direct_reverse` evidence). Sample ~100–150 uniformly across
   the gold pairs (de-en, de-fr, de-sv, fr-de, fr-it, sv-de, en-sv).
2. Label them correct/incorrect with an independent LLM judge (same protocol as
   `precision_gold.py`), spot-check by hand, and append to a NEW gold
   (`src/tests/data/reverse_only_gold.tsv`) — do **not** pollute `precision_gold.tsv`,
   whose strata assumptions differ.
3. **Decision rule:** proceed only if reverse-only precision is high enough to ship at the
   `is_good` bar (target ≳ 0.9, i.e. comparable to the existing gap-fill precision). If it
   is materially lower, either gate which reverse-only edges qualify (e.g. require the
   B-side edge to be the target's *primary*/low-fan-out sense) or stop and record the
   numbers.

## Step 1 — implement (only if Step 0 passes)

Two design choices; A/B both if cheap.

- **(a) Give the row the target's B-side lexentry.** Change `direct_reverse` in
  `infer.sql` to carry the B→A edge's `lexentry`/`sense_num`/`sense` (currently nulled).
  Then a reverse-only row is is_good-eligible. **Risk:** the schema convention is that
  `lexentry` is the *source* identity; downstream (`generic.py`, `wdweb.py`, `tei.py`,
  and the `infer`/`infer_grouped` GROUP BYs) may rely on that. Audit every consumer of
  `lexentry` before adopting.
- **(b) Relax the `is_good` gate.** In `generic.py`, allow a null-lexentry row to be
  is_good when it is reverse-confirmed and scores ≥ threshold. Narrower blast radius than
  (a) but changes the meaning of is_good; check the size thresholds memory
  (pairs vanish below 5000 headwords / 10000 translations).

Either way, raise the reverse-only score to clear the threshold: a stated reverse edge is
direct human evidence, so a dedicated `REVERSE_ONLY_SCORE` (≥ `IS_GOOD_THRESHOLD`, e.g.
15–20) in `scoring.py` is more honest than leaning on `REVERSE_SCORE + REVERSE_CORROBORATION`.
Keep the corroboration bonus stacking on top for reverse edges that also have a path.

## Step 2 — measure (the harness can't do this honestly via held-out recall)

The held-out reconstruction harness (`evaluate.py`) is **blind to this change**: it scores
`source='indirect'` only, and even a reverse-aware `build_pred` measures reverse recall as
an *upper bound* (the boosted gold A→B edges are the ones with a mirror B→A — bidirectional
pairs inflate it). So measure reverse-only value two honest ways instead:
1. **Production count:** rebuild the 5-lang subset (`de en fr it sv`) — recipe in
   `prompt-01-sense-tightened-backlink.md` Step 2 — and count the new is_good edges per
   pair (`infer` rows that become `score ≥ 15 AND` ship-eligible).
2. **Precision:** the Step-0 reverse-only gold gives the FP rate of those new edges.
   Confirm the `gehen→gå`/`gehen→åka` probes stay green and existing pairs don't regress.

## Ship criterion

Adopt only if: reverse-only precision (Step 0) clears the is_good bar; the production count
is a material recall gain; the probes stay green; no downstream consumer breaks (run the
unit tests, `test_e2e.py` especially); and pairs don't cross the
silent size thresholds the wrong way. Do not commit unless asked.

## Key files

- `src/infer.sql` — `direct_reverse` view (lexentry nulled) and the `infer` `UPDATE`
- `src/scoring.py` — `REVERSE_CORROBORATION`, `REVERSE_SCORE`, `IS_GOOD_THRESHOLD`
- `src/generic.py` — the `is_good` definition (`score >= ... AND lexentry IS NOT NULL`)
- `src/evaluate.py` — reverse-aware `build_pred`, `--reverse-sweep` (held-out is upper bound)
- `src/precision_gold.py` — gold + judge protocol to mirror for the reverse-only gold
- `notes/suggestions/inference-improvement-ideas.md` — full investigation + "IMPLEMENTED"
