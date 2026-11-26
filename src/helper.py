import os
import sys
import glob
from contextlib import closing
from itertools import permutations
import sqlite3

from languages import language_codes3, language_names

supported_langs = [
    "bg",
    "ca",
    "cs",
    "de",
    "da",
    "el",
    "en",
    "es",
    "et",
    "fi",
    "fr",
    "ga",
    "id",
    "it",
    "ja",
    "ku",
    "la",
    "lt",
    "mg",
    "nl",
    "no",
    "pl",
    "pt",
    "ru",
    "sv",
    "tr",
    "zh",
]


# Wire format of the flat list columns (trans_list, sense_list, pronun_list)
# that pipeline stages pass through single SQLite text values. Producers
# (group_concat in process/generic/wdweb SQL, AggByScore in infer.py) and
# decoders (tei.py, wdweb.py, evaluate.py) all reference this one constant --
# a drift between them would corrupt decoding silently, not loudly.
PIPE_SEP = " | "


def split_pipe_list(text):
    """Decode a PIPE_SEP-joined list column; None (SQL NULL) -> []."""
    return text.split(PIPE_SEP) if text is not None else []


def dict_dir():
    """Output root for all generated databases (raw/processed/infer/...).

    Defaults to ``dictionaries``; override with ``WIKDICT_DICT_DIR`` (e.g. to build
    into a temp dir for the end-to-end test). Resolved per call so a test can set
    the env var after import. Mirrors ``WIKDICT_STORE`` in sparql/store.py.
    """
    return os.environ.get("WIKDICT_DICT_DIR", "dictionaries")


def attach_spec(subdir, name, alias):
    """An entry for make_targets' ``attach`` list: ``'<dir>/<subdir>/<name>.sqlite3' AS <alias>``.

    Returns the spec without the ``ATTACH DATABASE`` keyword -- make_targets
    prepends that. dict_dir() is resolved here, matching per-call resolution.
    Read-only, so a missing input errors instead of being created empty (which
    `make` would then take as an up-to-date target).
    """
    return "'file:%s/%s/%s.sqlite3?mode=ro' AS %s" % (dict_dir(), subdir, name, alias)


def tei_base_name(from_lang, to_lang):
    """Filename of a pair's TEI dictionary (without directory), e.g. 'deu-eng.tei'.

    Shared by the tei.py writer and the generated.mk emitter / kobo- and
    stardict-target lists below: if the two sides disagree, `make kobo` and
    `make stardict` silently build nothing."""
    return "%s-%s.tei" % (language_codes3[from_lang], language_codes3[to_lang])


def make_targets(lang, out_path, targets, in_path=None, only=None, sql=None, attach=()):
    os.makedirs("%s/%s" % (dict_dir(), out_path), exist_ok=True)
    conn = sqlite3.connect("%s/%s/%s.sqlite3" % (dict_dir(), out_path, lang), uri=True)

    with closing(conn):
        # Enable loading SQLite extensions (needed for spellfix1)
        conn.enable_load_extension(True)

        try:
            conn.execute("ATTACH DATABASE " + attach_spec(in_path, lang, in_path))
        except sqlite3.dbapi2.OperationalError:
            print("Error attaching ", in_path, lang, "database")
            raise

        for a in attach:
            conn.execute("ATTACH DATABASE " + a)

        if sql:
            cur = conn.cursor()
            cur.execute(sql)
            from tabulate import tabulate

            print(tabulate(cur, [col[0] for col in cur.description]))
            return

        print("%s/%s:" % (out_path, lang), flush=True, end=" ")
        for name, f in targets:
            if not only or only == name:
                print(name, flush=True, end=" ")
                f(conn, lang)
        conn.commit()
        if not only:
            print("analyze", flush=True, end=" ")
            conn.execute("ANALYZE main")
        print()


def koreader_dict_list():
    """Generate KOReader's downloadable-dictionary list for all built StarDict
    dictionaries, as a self-contained Lua module printed to stdout.

    The module returns a table of dictionary entries. It is meant to be saved
    as KOReader's `frontend/ui/data/dictionaries_wikdict.lua` and merged into
    `dictionaries.lua` with:

        for _, d in ipairs(require("ui/data/dictionaries_wikdict")) do
            table.insert(dictionaries, d)
        end

    Iterates the StarDict dirs that actually exist (so only pairs with a
    published zip are listed) and reads the headword count from each `.ifo`.
    """
    base_url = "https://download.wikdict.com/dictionaries/stardict"
    entries = []
    for ifo in sorted(glob.glob("%s/stardict/wikdict-*/stardict.ifo" % dict_dir())):
        pair = os.path.basename(os.path.dirname(ifo))  # e.g. "wikdict-de-en"
        from_lang, to_lang = pair[len("wikdict-") :].split("-")

        wordcount = None
        with open(ifo, encoding="utf-8") as f:
            for line in f:
                if line.startswith("wordcount="):
                    wordcount = int(line.split("=", 1)[1].strip())
                    break

        entries.append(
            {
                "name": "%s-%s (WikDict)"
                % (language_names[from_lang], language_names[to_lang]),
                "lang_in": language_codes3[from_lang],
                "lang_out": language_codes3[to_lang],
                "entries": wordcount,
                "url": "%s/%s.zip" % (base_url, pair),
            }
        )

    entries.sort(key=lambda e: e["name"])

    print("-- WikDict bilingual dictionaries for KOReader.")
    print(
        "-- Generated by wikdict-gen: `python3 src/helper.py koreader`. Do not edit by hand."
    )
    print("-- Source: WikDict (Wiktionary via DBnary, https://www.wikdict.com).")
    print("-- License: CC BY-SA 4.0.")
    print("return {")
    for e in entries:
        print("    {")
        print('        name = "%s",' % e["name"])
        print('        lang_in = "%s",' % e["lang_in"])
        print('        lang_out = "%s",' % e["lang_out"])
        print("        entries = %d," % e["entries"])
        print('        license = "CC BY-SA 4.0",')
        print('        url = "%s",' % e["url"])
        print("    },")
    print("}")


BASELINE_PATH = "src/tests/translation_baseline.tsv"


def translation_stats():
    """Per source edition: ``(definition_ratio, total_translations)``, summed
    across all of the edition's raw pairs.

    The *ratio* is the fraction of translations carrying a sense definition (the
    high-quality path, ``translation_sense``) rather than only a gloss hint; the
    sense<->translation linkage drifts per edition in dbnary, so a per-edition
    ratio catches a linkage collapse (e.g. a query that silently stops matching).
    The *count* catches the orthogonal failure the ratio is blind to: an edition
    (or the upstream dump) shedding most of its translations while the ratio holds
    steady -- e.g. the 2026-06 Malagasy edition lost ~80% of its translations
    (mg-en 1917 -> 358) yet its already-~0 ratio never moved, silently pushing
    en-mg below the publish thresholds.
    """
    linked = {}
    total = {}
    for path in glob.glob("%s/raw/*-*.sqlite3" % dict_dir()):
        src = os.path.basename(path).split("-")[0]
        with closing(sqlite3.connect(path)) as conn:
            try:
                n_sense = conn.execute(
                    "SELECT count(*) FROM translation_sense"
                ).fetchone()[0]
                n_total = conn.execute("SELECT count(*) FROM translation").fetchone()[0]
            except sqlite3.OperationalError:
                continue  # pair not built yet / tables missing
        linked[src] = linked.get(src, 0) + n_sense
        total[src] = total.get(src, 0) + n_total
    return {
        src: (linked[src] / total[src], total[src]) for src in total if total[src]
    }


def check_translations(rel_drop=0.5, ratio_floor=0.01, count_floor=200):
    """Flag source editions whose definition ratio *or* translation count
    collapsed vs the baseline.

    Two regressions hide from the empty-db check, both caught here:
    1. The edition loses its sense<->translation linkage -- the gloss path keeps
       ``translation`` non-empty, so only the *ratio* of definition-bearing rows
       drops.
    2. The edition (or upstream dump) sheds most of its translations -- the
       *count* drops while the ratio is unchanged. This is the 2026-06 Malagasy
       collapse (every mg-* pair ~-80%) that pushed en-mg out of the downloads
       and the web picker with no error anywhere.

    Editions legitimately near zero are excluded by the floors so they can't
    false-positive; a real regression trips ``rel_drop``. Regenerate the baseline
    after an intentional change with::

        uv run src/helper.py translation-baseline > src/tests/translation_baseline.tsv
    """
    if not os.path.exists(BASELINE_PATH):
        print(
            f"No translation baseline at {BASELINE_PATH}; skipping "
            f"(create it with `uv run src/helper.py translation-baseline > {BASELINE_PATH}`)"
        )
        return
    baseline = {}
    with open(BASELINE_PATH) as f:
        for line in f:
            if line.strip():
                ed, ratio, count = line.split()
                baseline[ed] = (float(ratio), int(count))
    current = translation_stats()
    bad = []
    for ed, (base_ratio, base_count) in baseline.items():
        cur_ratio, cur_count = current.get(ed, (0.0, 0))
        if base_ratio >= ratio_floor and cur_ratio < base_ratio * rel_drop:
            bad.append(f"{ed} definition-ratio {base_ratio:.1%} -> {cur_ratio:.1%}")
        if base_count >= count_floor and cur_count < base_count * rel_drop:
            bad.append(f"{ed} translation-count {base_count} -> {cur_count}")
    for msg in bad:
        print(f"REGRESSION: {msg}")
    if bad:
        sys.exit(1)
    print("Definition ratios and translation counts ok")


if __name__ == "__main__":
    if sys.argv[1] == "all_pairs":
        print(
            " ".join(
                from_lang + "-" + to_lang
                for from_lang, to_lang in permutations(supported_langs, 2)
            )
        )
    elif sys.argv[1] == "all_langs":
        print(" ".join(supported_langs))
    elif sys.argv[1] == "koreader":
        koreader_dict_list()
    elif sys.argv[1] == "translation-baseline":
        for ed, (ratio, count) in sorted(translation_stats().items()):
            print(f"{ed}\t{ratio:.4f}\t{count}")
    elif sys.argv[1] == "check-translations":
        check_translations()
    elif sys.argv[1] == "makefile":
        for from_lang, to_lang in permutations(supported_langs, 2):
            tei = "dictionaries/tei/" + tei_base_name(from_lang, to_lang)
            print("dictionaries/kobo/dicthtml-%s-%s.zip: %s" % (from_lang, to_lang, tei))
            print("dictionaries/stardict/wikdict-%s-%s: %s" % (from_lang, to_lang, tei))
    elif sys.argv[1] in ("kobo-targets", "stardict-targets"):
        # The existence-filtered target lists for `make kobo` / `make stardict`:
        # only pairs whose with-inflections .tei exists at the top level of
        # dictionaries/tei (tei.py writes <5000-headword pairs to tei/small/ and
        # skips 0-headword pairs entirely, so their .tei is absent).
        fmt = (
            "dictionaries/kobo/dicthtml-%s-%s.zip"
            if sys.argv[1] == "kobo-targets"
            else "dictionaries/stardict/wikdict-%s-%s.zip"
        )
        for from_lang, to_lang in permutations(supported_langs, 2):
            if os.path.exists("dictionaries/tei/" + tei_base_name(from_lang, to_lang)):
                print(fmt % (from_lang, to_lang))
    else:
        print("Unknown command %s" % sys.argv[1])
        sys.exit(1)
