# Open items from the whole-project review

Only unfixed items, as of 2026-11-24.

## Checks that can't fail

- **`Makefile` `check`** ends in `; true`; **`raw-check`** in `|| true` (also swallows
  sqlite3 errors). Empty DBs only echo.
- **`src/helper.py` `check_translations`** skips when `translation_baseline.tsv` is
  absent — the only real gate is a no-op on a fresh clone.
- **`src/helper.py` `make_targets`** — `ATTACH` of a missing input creates an empty DB
  that satisfies existence checks. Attach inputs via `file:…?mode=ro` (as `tei.py`
  does); `src/sitemap.py` connect has the same issue.
- **`Makefile` `evaluate: dictionaries/infer.sqlite3`** — a newer processed DB triggers
  the infer recipe, which starts with `rm -f`. Make it order-only (`| …`) or drop it.

## Robustness

- **`src/tei.py:335`** `gender_mapping[...]` KeyErrors on an unmapped dbnary gender,
  aborting `make tei`; use `.get()` like POS.
- **`src/sparql/run.py`** `raw <pair> --only <query>` can't succeed: the merge script
  runs unconditionally. Skip it when `only` is set.
- **`src/sitemap.py`** — headwords not percent-encoded (`km/h`, `a cappella`); top-100
  query lacks `DISTINCT`.
- `" | "` list encoding is lossy for translations containing `" | "` (rare).
- Latent: `infer.sql` `direct_reverse` doesn't swap importance columns; `infer.sql`
  relies on SQLite's bare-column-with-`max()`; `wdweb.py` unqualified `entry`/`form`
  with two attached DBs depends on attach order.

## Tests and tooling

- No coverage: `tei.py`, `check_translations`, `sitemap.py`, `evaluate.py` held-out
  half (`_counts`, `_fbeta_pr`).
- **`src/tests/test_results.py`** hardcodes CWD-relative `dictionaries/infer.sqlite3`:
  run from `src/`, both tests silently skip. Use `helper.dict_dir()`.
- `pyproject.toml`: ruff configured but not declared; `pyglossary` used by Makefile but
  undeclared; no CI.
- `.PHONY` misses `all`, `check`, `clean`, `evaluate`, …
- `src/sparql/store.py` docstring says *default* graph; code uses named graphs.
- `src/parse.py` `handle_entityref` is dead under `convert_charrefs=True`.
