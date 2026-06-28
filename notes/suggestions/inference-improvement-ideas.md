# Ideas to improve translation inference

**Date:** 2026-06-27. Produced by a 17-agent analysis (4 diverse-lens ideators →
consolidation → adversarial judges that verified each idea against the real
`dictionaries/infer.sqlite3` (45 GB) and the raw/processed DBs), followed by a
hands-on data dig. Read the **caveat on idea #1** before acting on it.

## Bottom line

The dbnary `nym` table (synonym/hypernym/hyponym) is **extracted but read by nothing
downstream** — the obvious latent signal. But on inspection the obvious nym ideas
mostly don't survive: the precision idea (hypernym filter) is defeated because the
data doesn't encode the leaks as hyper/hyponyms, and the recall idea (synonym-aware
backlink) collides with the `gehen→åka` probe. The single mechanism most likely to
move precision — sense-tightening the backlink — is now **tested and dead** (see the
next section): it is a no-op on *every* measured FP because lexentry-coupling is
redundant with the gloss-string match already in `infer.sql`. The deeper truth is that
**precision is already ~91 % and near a data-imposed ceiling**: the residual false
positives are genuine cross-lingual sense-granularity mismatches, and the judges'
consensus is that **recall is the bottleneck**, not precision.

## Tested — empirical results (2026-06-27, run 2)

Ran prompt-01's Step-0 gate and prototyped the related precision ideas on the built
`infer.sqlite3` (no rebuild). Three pillar claims were independently re-derived by a
4-agent verification pass. **Every pivot-side precision mechanism fails; the only clean
lever points at recall.**

**#1 sense-tightened backlink — DEAD (not "partly viable").** Augmenting the backlink
join with pivot `lexentry` (± NULL-guarded `sense_num`) demotes **0 / 32** confirmed-bad
FPs and wrongly demotes **1 / 633** correct gap-fills. The reason is deeper than the
gloss-model caveat below: the `+` credit *already* requires a gloss-string match
(`back_sense = t2.sense`), and a matched gloss almost always sits within one pivot
lexentry — so lexentry-coupling is **redundant**, a no-op even on sense-model pivots.
The real sense-model FPs (`bedauern→sörja` via `fr+:regretter`, `pl+:żałować`) are
*within-lexentry* polysemy leaks — `regretter` = regret **and** mourn under one
`lexentry`+`sense_num`, the gloss genuinely matches the wrong-but-related sense — so no
pivot-identity signal can separate them.

**Pivot-side penalties — all hit the same retention cliff** (demote @ keep threshold 15,
32 confirmed-bad vs 633 correct gold gap-fills):

| mechanism | FP demoted | correct retained |
|---|---|---|
| target-side backlink (1/rev-fanout) | 25 % | 78 % |
| pivot-correlation discount `/(1+c)` | 94 % | 9 % |
| evidence-clustering (mutual-translation components) | 94 % | 8 % |
| cluster **+** reverse-edge rescue | 97 % | 38 % |
| cross-target domination (K=2) | 65 % | 70 % |

Target-side backlink is refuted by the probe (`åka→en` is *more* specific than `gå→en`,
so it favours the leak). The cluster/correlation penalties demote the FPs, but the same
micro-structure — two `+` pivots whose words mutually translate (e.g. `baie/zatoka/lahti`
= bay) — is exactly what a *correct* corroborated 2-pivot fill looks like (`Bucht→creek`,
`Hafen→dock`, `Mütze→toque`), so removing 94 % of FPs costs ~91 % of correct
near-threshold fills. **Decisive:** the one precision-safe signal (reverse edge) is
statistically **independent** of pivot mutual-translation (reverse fires on 32.8 % of
cluster-demoted correct vs 29.4 % of cluster-kept) — so a rescue recovers a flat ~⅓ of
*whatever* the penalty demotes and can never close the gap (net ≈ 12.6 correct lost per
FP removed; net-negative F0.5 against the 10:1 population). Cross-target domination also
fails its own motivating probe (`åka`'s `{en,pt}` ⊄ `gå`'s pivot set).

This **confirms the data-imposed precision ceiling**: residual FPs are graph-isomorphic
to correct fills under every feature computable from our own dbnary edges. Only an
**external** sense signal (gloss embeddings / cross-lingual word embeddings; both
need-rebuild + an external model) could separate `regretter=regret` from
`regretter=mourn`.

**The open frontier is recall, via the reverse edge.** A direct reverse edge (does the
target translate back to the source — `processed[b-a]: tv→fv`) fires on **0 / 32**
high-conf FPs and **204 / 633 (32 %)** correct. It is *not* zero-FP in general (3 / 62 of
all incorrect — the borderline-polysemy `öffentlich→open`, `bend→buga`, `jägare→Flieger`)
but ~6.7× enriched toward correct. These are bidirectional dbnary entries currently
scored `REVERSE_SCORE=2` and then **dropped** (`all_inputs` drops `direct_reverse`
whenever a `with_lexentry` row exists — always true for gap-fills) and invisible to
`evaluate` (filters `source='indirect'`). Held-out reconstruction recovers only 12–17 %
of gold; the reverse edge is large, precision-safe recall headroom:

| pair | recall now | reverse-edge headroom |
|---|---|---|
| de-sv | 11.8 % | **+35.4 %** |
| sv-de | 14.3 % | **+37.4 %** |
| de-fr | 13.1 % | +17.0 % |
| fr-de | 17.0 % | +19.3 % |
| en-sv | 17.3 % | +20.6 % |
| fr-it | 15.4 % | +2.0 % |

**Next step (not another precision penalty):** make the reverse edge contribute as a
corroboration term — gated on first fixing the harness so it is measurable (`all_inputs`
stops dropping `direct_reverse`; `evaluate.build_pred`/`pred` become reverse-aware). This
is the "make `pred` reverse-aware" meta-finding below, now justified by measured headroom.

### IMPLEMENTED — reverse-edge corroboration (2026-06-27, branch `reverse-edge-corroboration`)

Built and validated end-to-end (no production rebuild; the source change is staged):

- **`scoring.REVERSE_CORROBORATION = 10`** — a flat bonus added to an A→B infer row
  when the target carries a stated reverse edge (B→A).
- **`infer.sql`** — after `infer` is built, `UPDATE infer SET score = score + ${reverse_corrob}`
  where a `with_lexentry` direct `b→a` row (`tv→fv`) exists (indexed via `w_lex_idx`).
  The `is_good` `lexentry IS NOT NULL` gate (`generic.py`) confines the lift to forward
  rows; reverse-only (null-lexentry) edges are boosted but stay non-good.
- **`evaluate.py`** — `build_pred` is reverse-aware (boosts existing `pred` rows only,
  to mirror the shipped is_good scope — no reverse-only inserts); new `--reverse-sweep`.
  Held-out recall is reported as an **upper bound** (the boosted gold A→B edges are the
  ones with a mirror B→A, so bidirectional pairs inflate it); the honest signals are gold
  P / retain.

Measured (`evaluate --reverse-sweep`, full DB, thr 15): rev 0→10 leaves **gold P
0.912→0.913** (precision-safe), lifts **retain 0.972→0.978** (no cliff — the opposite of
every demotion mechanism above), keeps probes green (`gå:P åka:P`), and raises held-out
recall 0.148→0.211 (upper bound). Production precision of reverse-confirmed gap-fills is
**98.6 %** (204/207 labelled) vs a 91 % base rate. Subset rebuild confirms the production
`UPDATE`: `gehen→gå` (reverse edge) gains +10 on every sense — the walk-sense `01` row
crosses 10→20 into is_good — while `gehen→åka` (no reverse edge) stays 10.6, and `gehen`'s
shipped `infer_grouped` trans_list is `gå | sträcka sig` (åka absent). The boost is
selective: 24 % of de→sv targets, 16.3 % of gap-fills. Unit tests pass (25/25).

**Does a full rebuild add anything? No** — the only output downside the harness can't see is
the `AggByScore` diversity gate (F0.5 bypasses it). Measured directly on the on-disk rev=0
`infer` table by re-running `AggByScore` with vs without the +10 boost (no rebuild), across
16 pairs / 14 non-gold languages: only **2.63 % of trans_lists change**, and **adds outnumber
drops 1.8×** (24.5k vs 13.6k) in every pair. An adversarial bilingual panel judged 160 sampled
drops: **51 % improvement, 39 % lateral, 10.6 % regression** (upper bound — judges were told to
lean regression). The regressions share one signature: the dropped target was the *sole carrier
of a secondary sense* on a polysemous source (`prawo` keeps Recht, loses Gesetz/statute; `bytí`
keeps Wesen, loses Sein/being) — secondary-sense, not headword, losses; scattered (≤2/10 per
pair), not localized. Net a clear precision gain; the churn is not a noticeable downside, and a
full rebuild is needed only to *produce* the shipped dictionaries, not to *decide* the change is
sound. Cheap future guard (not a blocker): don't drop a target that uniquely covers a distinct
sense/gloss cluster.

**Open → now MEASURED and rejected (2026-06-27, run 3):** the *bigger* recall headroom is
reverse-**only** gap-fills (B→A stated, no forward path) — blocked by the `is_good`
lexentry rule, since those edges have a null lexentry. The population is large (full DB,
reverse-only / is_good): **de-en +69.8 %, fr-de +65.2 %, sv-de +48.3 %, de-fr +45.4 %,
de-sv +36.9 %, en-sv +25.3 %, fr-it +3.4 % (+44.3 % overall)**. But Step 0 of
`prompt-02-reverse-only-headroom.md` was run and the **precision gate FAILED** — see
"Tested — reverse-ONLY precision" below. The corroboration above (reverse edge *plus* a
forward path) remains the safe, measured subset; the reverse-*only* tail is not shippable.

### Tested — reverse-ONLY precision (2026-06-27, run 3) — GATE FAILED

Ran `prompt-02`'s Step 0 on the built `infer.sqlite3` (no rebuild). Sampled **25
reverse-only gap-fills per gold pair (175 total)**, uniform within each pair's
`sources='direct_reverse'` population, and labelled each correct/incorrect with an
independent 3-lens LLM judge (neutral / adversarial / sense-range, mirroring
`precision_gold.py`). Frozen as `src/tests/data/reverse_only_gold.tsv`.

**Reverse-only precision = 0.754** (132 correct / 43 incorrect) — materially below the
~0.91 gap-fill precision and the ≳0.9 ship bar. This *quantifies what the corroboration
was doing*: the same reverse signal is 98.6 % precise **with** a forward path and only
75 % **without** one. Per pair, all under 0.9:

| pair | precision | | pair | precision |
|---|---|---|---|---|
| de-sv | 0.880 | | de-en | 0.720 |
| fr-de | 0.800 | | en-sv | 0.720 |
| sv-de | 0.800 | | de-fr | 0.680 |
| | | | fr-it | 0.680 |

High-confidence-only is still just 0.871; the "cleanest" real-headword∩single-word
stratum is *worse* (0.660). The 43 FPs are the predicted uncorroborated single-edge
leaks: false friends (`mit→bila`, `ausstrahlen→radiera` [radera=erase], `flink→vigilant`,
`final→final`), POS mismatches (`pellet→pelletera` noun→verb, `för tidigt född→Frühchen`
adj→noun, `pulmonary→surfaktant`), wrong-species (`Birkhuhn→western capercaillie`), and
hyponym/near-miss (`ausbessern→améliorer`, `micro→microspia`, `étonné→allibito`).

**No cheap structural gate recovers a worthwhile high-precision subset** (measured on the
175-row gold):

| gate | precision | kept (sample) | kept (population) |
|---|---|---|---|
| cognate string-sim ≥ 0.8 | 0.900 | 11 % | ~12–27 % |
| cognate ≥ 0.9 | 0.938 | 9 % | — |
| B-side fan-out ≤ 1 | 0.873 | 41 % | — |
| cog ≥ 0.85 ∧ fan-out ≤ 1 | 1.000 | 7 % (13 rows) | — |

The only ≥0.9 gates keep a small slice that is also the *lowest* recall value — cognates
(`Antikommutator→anticommutator`, `Neo-Noir→neo-noir`) are exactly the pairs a user can
already guess; the high-value non-cognate bulk (`Tierquäler→djurplågare`,
`Umhängetasche→satchel`) sits at 0.724. And the cognate gate still leaks `final→final`
(sim 1.0, false-friend POS) and `pellet→pelletera`. This is the same data-imposed
sense-granularity ceiling as the pivot-side FPs — a single uncorroborated edge carries no
feature (computable from our own dbnary) that separates the correct minor sense from the
leak.

**Plumbing finding (independent of precision):** `prompt-02`'s **design (a) is wrong**.
`infer.lexentry` is a *source*-side identity, and `tei.py` does
`JOIN prod_lang.entry e USING (lexentry)` (an INNER join to the source entry table). Giving
a reverse-only row the *target*'s B-side lexentry would never match a source entry → those
rows silently drop out of TEI → Kobo/StarDict. `wdweb.py` LEFT-joins (tolerant, but loses
POS/gender/forms). Also ~10–54 % of reverse-only source words are not real source headwords
at all (they are phrase/gloss translations authored by the *other* edition, e.g. de→sv
`'(auf sich) beruhen lassen'`), so no source lexentry exists for them regardless. Even if
precision had passed, only design (b) (relax the gate, keep null lexentry → website-only,
not converted formats) or a source-side written_rep→lexentry resolution would have been
viable — both larger than the prompt assumed.

**Verdict: do not implement.** Reverse-only is the same ceiling as precision overall; the
shipped corroboration is the safe subset. (Re-open only with an external sense signal —
gloss / cross-lingual embeddings — that could pre-filter the leaks.)

## The diagnosis (drives the whole ranking)

The recurring false positive is a **single-polysemous-pivot sense leak on the output
leg**. Confirmed on the built DB — every canonical FP rides a *perfectly*
round-tripping pivot (`backlink_score = 1`, the `+` marker), and the **same pivot
word also carries the correct target** at a far higher score:

| FP (incorrect) | score | pivots | correct sibling via same pivot | score |
|---|---|---|---|---|
| `gehen → åka` (probe) | 20.6 | `en+:go`, fr-:aller, pt+:ir | `gehen → gå` via `en+:go` | 172.5 |
| `champ → Weide` | 20 | `en+:field`, ku+:zevî | `champ → Feld` via `en+:field` | 220 |
| `tribu → Volk` | 20 | `en+:tribe`, ku+:eşîr | `tribu → Stamm` via `en+:tribe` | 110 |

So **backlink strength cannot separate the correct target from the leak — both are
`+`.** The current model's only sense guard is the gloss-string match
`backlink.back_sense = t2.sense` (`src/infer.sql:55`). The leak is on the pivot→target
leg.

## Ranked ideas

### Tier 1

**#1 — Sense-tightened backlink** *(non-nym; precision; rebuild)* — **TESTED → DEAD,
see "Tested — empirical results" above (0/32 FPs demoted; redundant with the gloss
match).** Couple the
round-trip to the specific pivot **entry/sense** that produces the output edge —
match `back.lexentry`/`sense_num` to `t2.lexentry`/`sense_num` (both pivot-language
prefixed, so comparable) instead of the fragile gloss string. Re-weights existing
edges only (no fan-out retention cliff), same-pivot-language so it can't no-op,
measurable on the existing harness. **See the caveat below — a data dig shows this is
only partially viable.** Stand-alone implementation prompt:
`prompt-01-sense-tightened-backlink.md`.

### Tier 2 — promising, with guards (the best nym ideas live here)

**#2 — Synonym-expanded backlink validation** *(nym: synonym; recall)* — cleanest nym
win, but risky. Count a pivot's back-translation as a valid round-trip when it lands
on the source word **or a monolingual synonym of it**. Catch: it loosens the one lever
that suppresses leaks, and `gehen`'s synonyms (`fahren`/`laufen`) would validate the
travel-sense → **trips the `åka` probe**. Only viable if (a) the synonym-rescued
backlink is capped well below 1 (≤0.5) and (b) it fires only when there is no partial
exact backlink. Pairs naturally with #1.

**#3 — Nym-bridge corroboration for sparse pairs** *(nym: synonym; recall, sv/es)*.
Route `A —syn→ A' → pivot → B`, but **only as corroboration** of a target that already
has ≥1 regular indirect path (never invent new gap-fills), require the final pivot→B
edge to round-trip to the *original* source `A`, and tag rows `source='indirect'` or
the harness can't see them. Without those constraints it just re-creates the leak with
an extra hop.

**#4 — Source-side synonym convergence (additive boost only)** *(nym: synonym)*. If the
source word's synonyms independently converge on the same target via the same pivot,
add a small bonus. Keep the additive boost (aligned with "corroboration = sum", can't
drop correct rows); **drop any pivot-side downweight** — that is the reverted fan-out
penalty in disguise.

## Investigated and rejected (don't spend time here)

| Idea | Why (verified against data) |
|---|---|
| Hypernym/hyponym sense-leak filter *(nym)* | Leaks aren't encoded as hyper/hyponym (`bitch` is a *synonym* of doggess); FPs have strong backlinks so the gate never fires |
| Round-trip `+` gating for weak targets | 100 % of gold rows (633 correct **and** 62 incorrect) have a `+` path → fires on 0 rows |
| Gloss-similarity floor | The two glosses are in *different languages* (source vs pivot) → token Jaccard ≈ 0 for 99.8 % of paths; would floor everything |
| POS-consistency on indirect paths | ~85 % of FPs are *same-POS* (noun→noun); target POS is underdetermined (no target lexentry) |
| Reverse-edge strengthening *(nym)* | `direct_reverse` is excluded from `with_lexentry` → structurally invisible to the harness |
| Smarter diversity gate | F0.5 bypasses `AggByScore` entirely → unmeasurable; the recall-relaxing version re-admits leaks |
| Weaken backlink exponent (²→1.5) | "Improvement" is a measurement artifact — monotonic-up can't move the frozen gold's precision; equivalent to an unvetted threshold drop |
| Rarity-adaptive floor | The floor only touches NULL-backlink (least-validated) pivots — boosts the *weakest* evidence |

## Caveat on #1 (from the hands-on data dig — superseded by the test above)

> **Update:** #1 was subsequently *tested* and is dead — see "Tested — empirical
> results". The test shows the failure is broader than this caveat predicted: the
> tightening is a no-op even on sense-model pivots (it is redundant with the existing
> gloss match), not merely on the gloss-model ones described below. Keep this caveat for
> the gloss-model mechanism detail.

`#1` assumes the pivot's `lexentry`/`sense_num` can separate the walk-sense from the
travel-sense of a pivot like `go`. The data defeats this **for gloss-model pivot
editions (English and others)**:

- `eng/go` has a single verb lexentry `eng/go__Verb__1`; **all** verb translations
  (`gehen`, `åka`, `gå`, `fara`, `resa`, …) sit under it.
- Its `sense_num` is **NULL** on every translation edge. A `back.sense_num =
  t2.sense_num` equality join would be NULL=NULL (false in SQL) → it would **zero the
  backlink of every gloss-model pivot**, a catastrophic recall loss (the same failure
  mode that sank the cross-language `lexentry`-compare variant).
- The gloss *already* matches and *legitimately* conflates them: en→sv `go → åka` and
  en→de `go → gehen` both carry the identical gloss **"to move through space"**.
  Wiktionary itself files `gehen` and `åka` under the same English sense.

So #1 can only help FPs routed through **sense-model editions (fr/de/pl, which carry
real `sense_num`)**, not gloss-model ones — and `åka`/`champ→Weide`/`tribu→Volk` are
all English-pivot cases it can't touch. This is why the prompt's **Step 0 is a
no-rebuild feasibility gate**: measure the discrimination before paying for a rebuild.

The corollary: the genuine residual FPs are correlated low-corroboration (2-pivot,
near-threshold) cases where the same broad pivot sense is echoed across editions —
exactly where the reverted fan-out penalty lifted precision (0.91→0.97) but dropped
67 % of *correct* gap-fills. Precision is near a data-imposed ceiling; recall is the
more promising frontier.

## Meta-finding — harness blind spots (worth fixing first)

Several ideas are **unmeasurable or unshippable by construction** because of
`src/evaluate.py` / `src/precision_gold.py` blind spots:

1. Both F0.5 terms score raw `pred.score >= threshold` and **bypass `AggByScore`** —
   only `probe()` uses it. So any `trans_list`/diversity change is invisible to F0.5.
2. Everything filters `source='indirect'` — `direct_reverse` and any new edge type
   tagged otherwise move neither metric.
3. The frozen gold was mined at `thr=15`, so a monotonic-up scoring change keeps every
   gold row → gold precision literally cannot move (only recall does), so the precision
   term is blind to newly-admitted gap-fills (needs a fresh uniform re-mine + relabel).

Strengthening the harness (score `AggByScore` membership; make `pred` reverse-aware) is
itself a high-value change — it gates half the design space.

## Methodology

Lenses: nym / precision / recall / structural. 19 raw ideas → 12 consolidated → 11
adversarial verdicts (1 judge hit the schema retry cap; that idea, "synonym-consensus
reweight", reduces to #4's salvageable additive half — its pivot-side downweight is the
reverted fan-out penalty). All quantitative claims were verified against the built DB
and raw/processed SQLite. Rebuild/A-B recipe: 5-language subset (de/en/fr/it/sv) re-run
of the `infer` step only — see the `prompt-01` file and the project memory
`scoring-ab-rebuild-recipe`.
