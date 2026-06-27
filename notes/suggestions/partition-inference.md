# Partition the inference step (the 47 GB bottleneck)

`dictionaries/infer.sqlite3` is currently 47 GB, built single-threaded by
one `executescript`, and is a global artifact: it depends on *all*
processed DBs and *every* generic/wdweb DB depends on it. Touch one
language and the entire inference re-runs, then everything downstream is
stale.

The math in `infer.sql` doesn't need a global table: every result row is
keyed by `(from_lang, to_lang)`, and computing pair (a→b) needs only
a→\*, \*→b and \*→a translations. Partitioning by `from_lang` (26 shards,
`infer-de.sqlite3` etc.) would:

- let Make parallelize inference across cores (`-j`),
- make rebuilds incremental — changing `sv` only rebuilds shards whose
  inputs include `sv`,
- keep individual files at a size where VACUUM/ANALYZE are feasible.

A shared, cheap-to-rebuild `all_trans.sqlite3` (the collect step) can stay
global as the common input. The `sources` and `source_details` columns in the
`infer` table are confirmed debugging helpers — nothing downstream reads them
(`infer.sql:118-119`), so dropping them (or only populating them under a debug
flag) should shrink the database substantially.
