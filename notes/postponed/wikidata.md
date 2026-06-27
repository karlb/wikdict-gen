# Wikidata lexemes vs. DBnary as WikDict's data source

**Bottom line:** Wikidata lexemes **cannot replace DBnary today** — they yield about **11% of DBnary's translation volume overall**, ~9% for a flagship pair like de‑en, and effectively nothing for ~15 of your 25 languages. But two things make this more interesting than a flat "no": (1) a Wikidata‑based pipeline would be **radically simpler** (a 560 MB weekly dump streamed straight into SQLite, no Virtuoso, ~80% of wikdict‑gen unchanged), and (2) Wikidata is a genuinely **useful CC0 supplement right now** — for a third of your language pairs it adds material volume, and for 90 pairs it already exceeds your current direct‑translation counts. The right move is a hybrid, not a migration.

All Wikidata numbers are live SPARQL counts from 2026‑06‑12; DBnary from the 2026‑06‑01 extraction; per‑pair comparison against your local Nov 2025 build. 12 of 14 load‑bearing claims were independently re‑verified; the two corrections were minor (a commit‑count and an edition‑history detail), neither changing the conclusion.

## The single fact that explains everything: the license wall

This is the root cause behind every coverage gap, so it's worth stating first. **Wiktionary is CC BY‑SA; Wikidata's lexeme namespace must be CC0.** Share‑alike content cannot be relicensed as public domain, so Wiktionary's enormous translation tables **legally cannot be mass‑imported into Wikidata**. Lexemes grow only through CC0/PD data donations (DWDS for German, COR for Danish, KBBI for Indonesian, Norwegian resources) plus slow manual work. WMF Legal's position is that bare facts — lemmas, forms, parts of speech — are not copyrightable and *can* be extracted, but **definitions/glosses are creative and cannot be copied**. The result is a corpus that is rich in word‑forms and poor in meanings — which is exactly backwards from what a bilingual dictionary needs. This is structural, not a temporary lag, and it's the reason DBnary (which extracts Wiktionary directly) is and will remain far ahead on translations.

## Current state, quantified

|                  | **Wikidata lexemes** (2026‑06‑12)                               | **DBnary** (2026‑06‑01)                                |
| ---------------- | --------------------------------------------------------------- | ------------------------------------------------------ |
| Coverage         | 1,548 languages, but a handful dominate                         | 28 Wiktionary editions (all 25 WikDict langs + et, sh) |
| Entries          | 1.53M lexemes                                                   | 8.5M lexical entries                                   |
| Senses           | 716k (only **37.5% of lexemes have any sense**)                 | 7.2M                                                   |
| **Translations** | 135k direct (P5972), **71% Norwegian**; ~884k via concept‑pivot | **13.4M**                                              |
| Update cadence   | weekly dump                                                     | twice monthly                                          |
| License          | **CC0**                                                         | CC BY‑SA                                               |

The killer is **per‑language sense coverage**. Only ~9 of your 25 languages have more than 15k senses (en 57.7k, nb 50.5k, sv 37.8k, nn 32.9k, ja 30.4k, it 25.9k, cs 25.3k, de 19.9k, ru 18.5k). The rest — **bg, ca, ga, lt, mg, ku, zh, nl, fi, tr, pl, pt, id, el, la** — are nearly empty at the sense level. And lexeme counts are uncorrelated with Wiktionary size: Catalan has ~691k DBnary entries but only 364 lexemes; German has 242k lexemes but senses on only ~8% of them (a forms‑only bot import).

### How you'd actually get translation pairs from Wikidata — three routes

1. **P5972 "translation" (direct sense→sense).** A rounding error: 135k statements total across all languages, 71% of them Norwegian nb↔nn. de→en has *394*. Ignore it.
2. **P5137 "item for this sense" pivot** (two senses sharing a concept Q‑item). **This is the only viable mechanism**, ~884k pivot pairs globally. Conceptually it's exactly what your `infer.sql` indirect‑inference already does — except concept‑mediated instead of string‑mediated, so it eliminates the `trans`‑string‑equality fragility in your current contract and links to entities (images, taxonomy) rather than strings.
3. **Glosses** (`skos:definition`). Near‑universal (every sense has one) but only ~1.25 languages per sense, so cross‑lingual coverage is thin (only 10,407 German senses carry an English gloss). Useful as *definitions in an entry*, not as translation pairs.

### Per-pair yield: the full 650-pair comparison

This is the most decision‑relevant result, and it's now measured across **all 650 pairs** (written to `notes/wikidata_vs_dbnary_per_pair.tsv` in your repo), not just spot checks:

- **218 of 650 pairs (33.5%)** have Wikidata pivot yield ≥25% of the DBnary count; 152 are ≥50%; **90 pairs exceed DBnary outright.** Median ratio across all pairs: 10.5%.
- **But Wikidata never reaches 25% on any large pair.** All 36 pairs with ≥50k DBnary rows sit at ≤19% (it‑en is the best at 19%; de‑en 9.4%; de‑fr 7.2%).
- The wins are concentrated in the **long tail**, where Wikidata's strong donated lexicons (Danish 99k, Bokmål 41k, Italian 65k, Latin 56k lexemes) outclass a weak source Wiktionary: e.g. it‑no 12.7×, no‑ru 6.6×, da‑ja 23.7×. Two pairs you currently ship empty — **en‑ku and bg‑mg** — have nonzero Wikidata data.

So: **useless where you're strongest, genuinely additive where you're weakest.**

## Feasibility and how you'd approach it

The pipeline impact is the pleasant surprise. Your minimal data contract is "everything from `process.py` onward reads only the raw SQLite dbs," so the source is swappable below that line.

- **Access:** the weekly `latest-lexemes.json.gz` is **562 MiB** (or 432 MB bz2). Stream it line‑by‑line into your existing raw `{lang}.sqlite3` / `{from}-{to}.sqlite3` tables. **No triple store, no SPARQL, no Docker, no 600 per‑pair SPARQL extractions** — pair tables become SQL joins over one senses table. The entire `src/sparql/` (~443 lines) + `virtuoso/` (~111 lines + Docker) layer is replaced by one `lexeme_dump_to_raw.py` (~300–500 lines, mostly Q‑id→lexinfo/OLiA mapping tables).
- **~80% of the Python survives unchanged** (process.py, infer.py + infer.sql, generic.py, wdweb.py, tei.py, helper.py, run.py), provided the converter honors your value conventions: synthesized `vocable` as `'{iso3}/{lemma}'` (so the two `substr`/`replace` parsers keep working), lexinfo POS names, Feminine/Masculine/Neuter/CommonGender, OLiA feature names for the de/en/sv inflection tables, `sense_num` as `'01'`.
- **Prototype effort: ~5–8 person‑days** for 2–3 languages; ~2–3 more weeks to productionize all 25 (language‑Q‑id policy for no/zh/ku/variants, lemma‑variant handling, pivot‑precision QC).

### Field-by-field mapping (where it's strong, weak, absent)

| Contract field                    | Wikidata equivalent                      | Verdict                                                                                                                      |
| --------------------------------- | ---------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `lexentry`                        | Lexeme ID (L42)                          | Drop‑in opaque key                                                                                                           |
| `written_rep`, `pos`, `sense_num` | lemma, lexicalCategory Q‑id, sense index | Clean                                                                                                                        |
| `form.*` (inflected forms)        | `forms[]` + grammaticalFeature Q‑ids     | **Stronger than DBnary** — DBnary gives you forms for only 6 of 26 langs; **20 langs currently have zero form rows** locally |
| `gender`                          | P5185                                    | Good where it matters (de 77%, fr 54%)                                                                                       |
| `pronun` (IPA)                    | P898 on forms                            | **Major regression — ~1–2% of DBnary's IPA**                                                                                 |
| **translations**                  | P5972 / P5137‑pivot                      | **The big gap** (see above)                                                                                                  |
| `importance.score`                | **No equivalent**                        | Needs a new signal — word frequency, QRank, or statement counts                                                              |

`importance.score` is the only field with *no* Wikidata source. Since `process.py` renormalizes against the top‑10000 average, only relative order matters, so a frequency list (wordfreq, OpenSubtitles, Leipzig) or QRank of the pivoted concept item would do — but picking a CC0‑compatible one with all‑25‑language coverage is unfinished work (one of the gap analyses didn't complete before a session limit). IPA being near‑absent is the other real loss.

## Output compatibility

**High.** All your formats (SQLite, TEI‑XML, Kobo, StarDict, KOReader) are downstream of the raw dbs and survive untouched; both sources share the OntoLex model so the mental mapping is clean. The *content* would differ:

- **Smaller** (fewer translation pairs) — the dominant downside.
- **Gains:** target‑language **glosses/definitions** in entries (DBnary mostly can't show these); **better inflection tables** for ~20 languages; **entity links** to concept items (images, IDs); and **cleaner input** — your `parse.py` wiki/HTML cleaners and the French dummy‑sense / German inflection hacks become no‑ops, and sense‑to‑sense links remove the string‑equality fragility in `infer.sql`.
- **License freedom:** output could drop CC BY‑SA and ship as **CC0 / any license** — a real win for downstream commercial/embedded/ML users. (Mixing both sources keeps the combined db CC BY‑SA, since share‑alike is viral.)

## Future outlook

**Wikidata's trajectory is positive but slow:** senses grew ~13× in six years but the recent pace is ~100–150k senses/year, and the WMDE 2026 plan contains **no lexeme‑specific initiatives** (the one relevant effort, the Lexica micro‑contribution tool, adds P5137 links — the signal you'd pivot on, but it's ~16 months since its last release). Abstract Wikipedia (entered beta March 2026) needs lexemes for NLG and could accelerate things, but its needs (forms + a few senses for sentence templates) don't specifically produce dense **bilingual** data, and it's years behind plan. Parity with DBnary across your 600+ pairs would require a step change nothing in current roadmaps suggests — realistically **5–10+ years out for most pairs, and never for your smallest languages** under the CC0 constraint.

**DBnary is healthy but carries two risks worth noting:**
- **Bus factor ≈ 1.** Gilles Sérasset authored ~90% of all commits and 75 of 83 in the last year. No announced succession. (Upside: he's responsive — he added **Danish in Oct 2024 specifically at WikDict's request**, and added Czech and Estonian editions in 2025–26.)
- **Per‑edition extractor breakage.** This is the steady‑state cost of template scraping: **Indonesian translations collapsed to 47** (a community format change, broken ~6 months, open issue #166), and **Estonian's 290k translations are currently stuck under a malformed graph URI** `<.../dbnary/>` instead of `<.../dbnary/est>` — which your `virtuoso/` graph‑name conventions would silently miss.

## Recommendation

Treat Wikidata lexemes as an **enrichment source now and a replacement candidate to re‑evaluate yearly** — don't migrate.

1. **Highest‑value move: enrich with CC0 forms.** This fixes a real gap — DBnary gives you inflected forms for only 6 of 26 languages; Wikidata fills 20 more (pl 0→34k, ru 0→~1.24M, etc.), feeding your search‑by‑inflected‑form FTS index and TEI form lists through the existing `form` table. A few days' work, CC0‑into‑CC‑BY‑SA is legally clean, output stays CC BY‑SA.
2. **Add P5137‑pivot pairs as one more candidate inside `infer.sql`'s scoring** to lift the long‑tail pairs where Wikidata beats you (the 218 pairs ≥25%), and to populate the currently‑empty en‑ku / bg‑mg.
3. **Optionally ship a small CC0‑only dictionary line** from lexemes alone (~11k pairs for de‑en today) for downstream users who can't accept share‑alike. Cheap by‑product of the prototype.
4. **Don't** move any DBnary‑derived content under CC0 — you don't hold the rights.

Two loose ends this surfaced, independent of the Wikidata question: your license strings in `src/helper.py:163` and `:171` (and wikdict.com/about) still say **"CC BY‑SA 3.0"**, but Wiktionary upgraded to 4.0 in June 2023 — probably should read 4.0. And it's worth deciding whether to query‑workaround DBnary's malformed Estonian graph URI before any et regeneration.

### Caveat on what wasn't verified
The one load‑bearing assumption I could *not* close is the **precision** of P5137‑pivot pairs — I measured quantity across all 650 pairs but not quality (the sampling agent hit a session limit). Concept‑pivoting can produce synonym cross‑products and register/granularity mismatches, just like your existing score‑10 indirect translations. Before relying on pivot pairs even as an `infer.sql` enrichment, sample ~100 de‑en pivots against your local `processed/de-en.sqlite3` and eyeball the failure modes. If you want, I can run that precision check now using the local dictionaries and the live query service.
