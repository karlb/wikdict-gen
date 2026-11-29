"""Single source of truth for the translation-scoring model.

The inference pipeline scores each candidate translation, combines the scores of
the different paths that reach the same target, then keeps the good ones. Every
constant of that model lives here so the model is legible in one place and a
change can be measured (see ``src/heldout.py``) instead of eyeballed.

The per-target combine is a plain ``sum(score)`` over a target's paths (see
infer.sql): corroboration from many pivots is evidence *for* a translation, so
there is deliberately no decay/penalty on extra paths.

Where each constant is used:
- ``src/infer.sql`` reads the edge weights via ``string.Template`` substitution
  done in ``infer.py:render_sql()`` (plain SQL can't import Python).
- ``AggByScore`` (``infer.py``) uses ``AGG_SCORE_STEP`` and ``FALLBACK_AGG_STEP``.
- ``generic.py`` uses ``IS_GOOD_THRESHOLD`` for ``is_good`` and ``FALLBACK_MIN_SCORE``.
- ``tei.py`` uses ``TEI_GOOD_SCORE`` / ``TEI_TARGET_GOOD`` for its adaptive cutoff.

Changing the model means changing it here and re-running ``src/run.py heldout``.
"""

# --- Edge weights: the raw score of a single translation path ----------------
# A translation stated directly in a source edition is strong evidence.
DIRECT_SCORE = 100
# Only the reverse edge exists (B->A but not A->B): weak evidence.
REVERSE_SCORE = 2
# Corroboration bonus added to an A->B target when the target also carries a stated
# reverse edge (B->A). A reverse edge is a human-curated translation of the *target*
# back to the source, so it is strong, precision-safe evidence the pair is real:
# measured 0/32 high-confidence false positives and 98.6% correct on the labelled gold
# (vs a 91% base rate), and it leaves the gehen->gå / gehen->åka probes green (gå round
# -trips, åka does not). Unlike REVERSE_SCORE (a standalone fallback that loses to any
# forward path), this is *added* to the forward score as corroboration, lifting
# near-threshold correct gap-fills that round-trip. The is_good "lexentry IS NOT NULL"
# gate (generic.py) confines the lift to forward rows and leaves reverse-only edges
# non-good. 0 disables it. See notes/suggestions/inference-improvement-ideas.md.
REVERSE_CORROBORATION = 10
# Per-pivot indirect cap: round(backlink_score * INDIRECT_MULTIPLIER, 1), so a
# perfectly back-linked pivot contributes at most this much. One indirect row is
# produced per pivot *language*. Linear, not squared, since 2026-11-27: rows it adds
# were ~9% wrong in two labelled samples (230 rows); heldout +86k value.
# Siblings (infer.sql) score the same way: heldout +334k (2026-11-28), rows it adds
# 3-15% wrong (280 labelled); weights 2-5 gained less.
INDIRECT_MULTIPLIER = 10
# Min score of a pivot path, also when its backlinks miss the source word (was 0:
# +72k heldout, 2026-11-29).
INDIRECT_FLOOR = 1

# --- Keep / group thresholds -------------------------------------------------
# generic.py: score >= this AND has a lexentry => is_good. Lowered 20 -> 15 after
# the precision gold's uniform [15,20) sample measured ~92% correct: admitting
# that band lifts held-out recall (0.142 -> 0.149) with gold precision and the
# gehen->åka probes unchanged, so combined F0.5 rises 0.438 -> 0.450 (the former evaluate.py).
IS_GOOD_THRESHOLD = 15
# generic.py ships non-good translations only for words without a good one, and
# only from this score up. Below it are single pivot paths with no or a weak
# (< 0.2) backlink: ~39% wrong in a labelled sample of real fallback rows, vs ~4%
# at 2..15. Raising it lost value at every backlink exponent (heldout sweep).
FALLBACK_MIN_SCORE = 2
# AggByScore diversity gate: each kept translation raises the bar for the next.
# Groups below IS_GOOD_THRESHOLD use the smaller FALLBACK_AGG_STEP, so a fallback
# group can ship a second target from 4. Measured on heldout (2026-11-27):
# step 20 -> 15 +11.5k value; fallback step 10 +97k, its added rows ~12% wrong.
# Step 15 -> 12 (2026-11-28) +12.1k; the 12-15 rows it adds price at 14% wrong.
# Fallback step 10 -> 4 (2026-11-29) +67k, labelled per 2-point band: 4-8% wrong down
# to 6, 17% at 4-6; 2 gained within noise.
AGG_SCORE_STEP = 12
FALLBACK_AGG_STEP = 4

# --- TEI adaptive threshold (tei.py) -----------------------------------------
# tei.py picks a per-pair min score so a pair with TEI_TARGET_GOOD good
# translations lands near a 0..TEI_CUTOFF_SCALE cutoff, after reserving a
# TEI_CUTOFF_BUFFER headroom of good translations that are always admitted.
TEI_GOOD_SCORE = 100
TEI_TARGET_GOOD = 45000
TEI_CUTOFF_BUFFER = 1000
TEI_CUTOFF_SCALE = 100
