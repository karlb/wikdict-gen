"""Held-out evaluation of inference against dbnary's own direct translations.

For a pair a->b, every word with direct a->b edges is evaluated: hide them, ship
what production would ship from the pivot (indirect) rows, and score that against
the hidden edges. The word's b->a edges are hidden too: their mirrors leak the
answer, and hiding only those would leave reverse evidence on wrong targets alone.
So reverse-evidence changes can't be measured here.

The gold is incomplete: most targets it calls wrong are correct synonyms. FP_LABELS
holds sampled FPs labelled once (ok/sense/wrong) per stratum (score band, slot);
their shares turn FP counts into expected ok/sense/wrong rows. That assumes a
change moves rows between strata; one adding a new kind of evidence needs its own
labelled sample.

  run.py heldout extract     # cache candidates + gold from infer.sqlite3
  run.py heldout eval [--pairs de-sv,sv-de]
"""

import multiprocessing
import os
import sqlite3
import time
from collections import defaultdict
from contextlib import closing
from itertools import groupby, permutations

from helper import PIPE_SEP, dict_dir, supported_langs
from infer import AggByScore
import scoring

# A wrong row costs as much as WRONG_COST correct ones; a right word under the
# wrong sense SENSE_COST.
WRONG_COST = 5
SENSE_COST = 1
LABELS = ("ok", "sense", "wrong")
FP_LABELS = os.path.join(os.path.dirname(__file__), "tests/data/heldout_fp_labels.tsv")
ALL_PAIRS = [f"{a}-{b}" for a, b in permutations(supported_langs, 2)]
VERSION = 2  # bump when SCHEMA or what extract_pair stores changes
SCHEMA = """
CREATE TABLE IF NOT EXISTS grp(gid INTEGER PRIMARY KEY, lexentry, sense_num, sense,
    from_vocable);
CREATE TABLE IF NOT EXISTS cand(gid, to_vocable, score, PRIMARY KEY (gid, to_vocable))
    WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS gold(gid, to_vocable, PRIMARY KEY (gid, to_vocable))
    WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS done(pair PRIMARY KEY, lo, hi, seconds);
"""


def infer_path():
    return f"{dict_dir()}/infer.sqlite3"


def cache_path():
    return f"{dict_dir()}/heldout.sqlite3"


def connect(path, ro=False):
    if ro:
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn = sqlite3.connect(path, timeout=3600)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def extract_pair(pair):
    t0 = time.time()
    a, b = pair.split("-")
    groups, cands, gold = [], [], []
    with closing(connect(infer_path(), ro=True)) as src:
        cur = src.execute(
            "SELECT from_vocable, source, to_vocable, lexentry, sense_num, sense, score "
            "FROM with_lexentry WHERE from_lang = ? AND to_lang = ? ORDER BY from_vocable",
            (a, b))
        for fv, rows in groupby(cur, key=lambda r: r[0]):
            rows = list(rows)
            if not any(r[1] == "direct" for r in rows):
                continue
            gids, ind, gd = {}, defaultdict(float), set()
            for _, source, tv, lex, sn, sense, score in rows:
                key = (lex, sn, sense or None)
                if key not in gids:
                    gids[key] = len(groups)
                    groups.append((*key, fv))
                if source == "direct":
                    gd.add((gids[key], tv))
                else:
                    ind[gids[key], tv] += score
            cands += [(g, tv, score) for (g, tv), score in ind.items()]
            gold += gd
    with closing(connect(cache_path())) as conn:
        conn.execute("BEGIN IMMEDIATE")
        base = conn.execute("SELECT coalesce(max(gid), 0) + 1 FROM grp").fetchone()[0]
        conn.executemany("INSERT INTO grp VALUES (?, ?, ?, ?, ?)",
                         ((base + i, *g) for i, g in enumerate(groups)))
        conn.executemany("INSERT INTO cand VALUES (?, ?, ?)",
                         ((base + g, tv, s) for g, tv, s in cands))
        conn.executemany("INSERT INTO gold VALUES (?, ?)",
                         ((base + g, tv) for g, tv in gold))
        conn.execute("INSERT INTO done VALUES (?, ?, ?, ?)",
                     (pair, base, base + len(groups) - 1, time.time() - t0))
        conn.commit()
    return pair, len(groups), len(cands), time.time() - t0


def stale():
    if os.path.getmtime(cache_path()) < os.path.getmtime(infer_path()):
        return True
    with closing(connect(cache_path(), ro=True)) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0] != VERSION


def extract(pairs=ALL_PAIRS, workers=6):
    """Cache every evaluated word's candidates and gold; skips cached pairs and
    starts over when infer.sqlite3 is newer or VERSION changed."""
    if os.path.exists(cache_path()) and stale():
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(cache_path() + suffix):
                os.remove(cache_path() + suffix)
    with closing(connect(cache_path())) as conn:
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version = {VERSION}")
        todo = [p for p in pairs if not conn.execute(
            "SELECT 1 FROM done WHERE pair = ?", (p,)).fetchone()]
    with multiprocessing.Pool(workers) as pool:
        for i, (pair, ng, nc, sec) in enumerate(pool.imap_unordered(extract_pair, todo)):
            print(f"{i + 1}/{len(todo)} {pair}: {ng} groups, {nc} cands, {sec:.0f}s",
                  flush=True)


def load(pair):
    """(rows, gold) of a cached pair. rows: dicts with lexentry, sense_num, sense,
    from_vocable, to_vocable, score. gold: {(lexentry, sense_num, sense,
    from_vocable): {to_vocable}}."""
    with closing(connect(cache_path(), ro=True)) as conn:
        lo, hi = conn.execute("SELECT lo, hi FROM done WHERE pair = ?", (pair,)).fetchone()
        rows = [
            dict(lexentry=lex, sense_num=sn, sense=s, from_vocable=fv, to_vocable=tv,
                 score=score)
            for lex, sn, s, fv, tv, score in conn.execute(
                "SELECT lexentry, sense_num, sense, from_vocable, to_vocable, score "
                "FROM cand JOIN grp USING (gid) WHERE gid BETWEEN ? AND ?", (lo, hi))
        ]
        gold = defaultdict(set)
        for *key, tv in conn.execute(
                "SELECT lexentry, sense_num, sense, from_vocable, to_vocable "
                "FROM gold JOIN grp USING (gid) WHERE gid BETWEEN ? AND ?", (lo, hi)):
            gold[tuple(key)].add(tv)
    return rows, gold


def ship(rows, is_good_threshold=scoring.IS_GOOD_THRESHOLD,
         fallback_min_score=scoring.FALLBACK_MIN_SCORE, group_filter=None, **_):
    """generic.translation over rows: {group key: (good, [(tv, score)])} of the kept
    groups, in trans_list order."""
    groups = defaultdict(lambda: defaultdict(float))
    for r in rows:
        key = (r["lexentry"], r["sense_num"], r["sense"], r["from_vocable"])
        groups[key][r["to_vocable"]] += r["score"]
    out, good_words = {}, set()
    for key, targets in groups.items():
        if group_filter:
            targets = group_filter(key, targets)
        if not targets:
            continue
        agg = AggByScore()
        for tv in sorted(targets):  # infer_grouped's stored step order
            agg.step(tv, targets[tv])
        good = max(targets.values()) >= is_good_threshold and key[0] is not None
        if not good and max(targets.values()) < fallback_min_score:
            continue
        tl = [t for t in agg.finalize().split(PIPE_SEP) if t]
        out[key] = (good, [(tv, targets[tv]) for tv in tl])
        if good:
            good_words.add(key[3])
    return {k: v for k, v in out.items() if v[0] or k[3] not in good_words}


def stratum(good, score, slot):
    """Calibration stratum of a shipped target. good: its group has a lexentry and
    reaches production's IS_GOOD_THRESHOLD (not a variant's, which would relabel
    the same rows)."""
    if not good:
        if score < 2:
            return "fb<2"
        return "fb2-15/1" if slot == 0 else ("fb2-10" if score < 10 else "fb10-15") + "/2+"
    if slot == 0:
        return ("g15-30" if score < 30 else "g30+") + "/1"
    return ("g<15" if score < 15 else "g15-20" if score < 20
            else "g20-30" if score < 30 else "g30+") + "/2+"


def fp_shares():
    """{stratum: {label: share}} of the labelled FPs ("hit" rows only check the
    judges)."""
    n = defaultdict(lambda: dict.fromkeys(LABELS, 0))
    with open(FP_LABELS) as f:
        next(f)
        for line in f:
            st, _, *labels = line.split("\t")[:4]
            for lab in labels:
                if st != "hit" and lab != "unsure":
                    n[st][lab] += 1
    return {st: {k: v / sum(c.values()) for k, v in c.items()} for st, c in n.items()}


def metrics(shipped, gold, shares):
    """Counts; ok/sense/wrong are expected rows of the senses with gold edges."""
    word_gold = defaultdict(set)
    for key, tvs in gold.items():
        word_gold[key[3]] |= tvs
    m = dict(words=len(word_gold), shipped=0, labelled=0, sense_hit=0,
             gold_sense=sum(map(len, gold.values())),
             gold_word=sum(map(len, word_gold.values())), **dict.fromkeys(LABELS, 0.0))
    word_shipped = defaultdict(set)
    for key, (_, tl) in shipped.items():
        g = gold.get(key)
        good = key[0] is not None and tl[0][1] >= scoring.IS_GOOD_THRESHOLD
        m["shipped"] += len(tl)
        word_shipped[key[3]] |= {tv for tv, _ in tl}
        if g is None:  # no gold edges in this sense: unlabelled
            continue
        for slot, (tv, score) in enumerate(tl):
            m["labelled"] += 1
            if tv in g:
                m["sense_hit"] += 1
                m["ok"] += 1
            else:
                for lab, share in shares[stratum(good, score, slot)].items():
                    m[lab] += share
    m["word_found"] = sum(len(word_gold[w] & s) for w, s in word_shipped.items())
    m["empty"] = len(word_gold) - sum(1 for s in word_shipped.values() if s)
    return m


def value(m):
    return m["ok"] - SENSE_COST * m["sense"] - WRONG_COST * m["wrong"]


def ratios(m):
    d = lambda x, y: x / y if y else float("nan")  # noqa: E731
    return dict(P=d(m["ok"], m["labelled"]), SR=d(m["sense_hit"], m["gold_sense"]),
                WR=d(m["word_found"], m["gold_word"]), empty=d(m["empty"], m["words"]))


_job = None  # (adjust, ship_params, shares), inherited by forked workers


def _eval_pair(pair):
    adjust, params, shares = _job
    rows, gold = load(pair)
    if adjust:
        rows = adjust(rows, pair)
    agg_step = scoring.AGG_SCORE_STEP
    scoring.AGG_SCORE_STEP = params.get("agg_score_step", agg_step)
    try:
        return pair, metrics(ship(rows, **params), gold, shares)
    finally:
        scoring.AGG_SCORE_STEP = agg_step


def evaluate(adjust=None, pairs=None, ship_params=None, workers=6):
    """{pair: counts} from the cache. adjust(rows, pair) -> rows may change scores and
    add/drop rows. ship_params: is_good_threshold, fallback_min_score, agg_score_step,
    group_filter(key, {tv: score}) -> {tv: score}."""
    if stale():
        raise SystemExit("Stale cache; run `heldout extract`.")
    global _job
    _job = (adjust, ship_params or {}, fp_shares())
    if pairs is None:
        with closing(connect(cache_path(), ro=True)) as conn:
            pairs = [p for p, in conn.execute("SELECT pair FROM done ORDER BY pair")]
    with multiprocessing.get_context("fork").Pool(workers) as pool:
        return dict(pool.imap_unordered(_eval_pair, pairs))


def summary(res):
    total = defaultdict(int)
    for m in res.values():
        for k, v in m.items():
            total[k] += v
    per = [ratios(m) for m in res.values() if m["words"]]
    macro = {k: sum(r[k] for r in per if r[k] == r[k]) / sum(r[k] == r[k] for r in per)
             for k in per[0]}
    return ratios(total), macro, total


def compare(base, variant):
    """Change in expected rows and value, the decision input: a variant is better
    if value rises."""
    b, v = summary(base)[2], summary(variant)[2]
    return {k: v[k] - b[k] for k in (*LABELS, "empty")} | {"value": value(v) - value(b)}


def print_report(res):
    from tabulate import tabulate

    keys = ("P", "SR", "WR", "empty")
    fmt = lambda r: [f"{r[k]:.3f}" for k in keys]  # noqa: E731
    print(tabulate([[p, m["words"], m["shipped"], *fmt(ratios(m)), f"{value(m):.0f}"]
                    for p, m in sorted(res.items())],
                   ["pair", "words", "shipped", *keys, "value"]))
    micro, macro, total = summary(res)
    print("micro", *fmt(micro), "| macro", *fmt(macro))
    print(" ".join(f"{k} {total[k]:.0f}" for k in LABELS), f"value {value(total):.0f}")


def run(action, pairs=None, workers=6, **_):
    pairs = pairs.split(",") if pairs else None
    if action == "extract":
        extract(pairs or ALL_PAIRS, workers)
    else:
        print_report(evaluate(pairs=pairs, workers=workers))


def add_subparsers(subparsers):
    p = subparsers.add_parser("heldout", help=__doc__.split("\n\n")[0])
    p.add_argument("action", choices=["extract", "eval"])
    p.add_argument("--pairs", help="comma-separated, default all")
    p.add_argument("--workers", type=int, default=6)
    p.set_defaults(func=run)
