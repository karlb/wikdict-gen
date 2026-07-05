#!/usr/bin/env -S uv run python
import argparse
import sqlite3
from contextlib import closing

from helper import dict_dir


def search_query(from_lang, to_lang, search_term, **kwargs):
    with closing(
        sqlite3.connect("%s/wdweb/%s-%s.sqlite3" % (dict_dir(), from_lang, to_lang))
    ) as conn:
        for r in conn.execute(
            """
                SELECT lexentry, written_rep, sense_list, trans_list
                FROM (
                        SELECT DISTINCT written_rep
                        FROM search_trans
                        WHERE form MATCH :term
                    )
                    JOIN translation USING (written_rep)
                ORDER BY
                    lower(written_rep) LIKE '%'|| lower(:term) ||'%' DESC, length(written_rep),
                    lexentry, coalesce(min_sense_num, '99'), importance * translation_score DESC
                LIMIT 100
            """,
            dict(term=search_term),
        ):
            print("%-40s %-20s %-80s %s" % r)


if __name__ == "__main__":
    sqlite3.enable_callback_tracebacks(True)

    import sparql.run as sparql_run
    import process
    import wdweb
    import infer
    import generic
    import evaluate
    import precision_gold

    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="cmd")
    subparsers.required = True

    def stage(name, func, help="", only=True, sql=True):
        p = subparsers.add_parser(name, help=help)
        p.add_argument("lang")
        p.set_defaults(func=func)
        if only:
            p.add_argument("--only")
        if sql:
            p.add_argument("--sql")

    # The per-language/per-pair pipeline stages all take a `lang` plus optional
    # --only/--sql; register them from one table instead of a near-identical
    # add_subparsers() in each module.
    stage("raw", sparql_run.do, help="execute sparql queries and create raw db", sql=False)
    stage("process", process.do, help="process raw db into a new processed db")
    stage("wdweb", wdweb.do, help="generate lang db for wikdict-web")
    stage("generic", generic.do)
    stage("infer-collect", infer.do, only=False)

    # Stages that take no `lang`, registered individually.
    subparsers.add_parser(
        "load-store", help="bulk-load the dbnary TTL dumps into the pyoxigraph store"
    ).set_defaults(func=sparql_run.do_load_store)
    subparsers.add_parser(
        "infer-collect-all", help="collect all processed pairs into infer.sqlite3"
    ).set_defaults(func=infer.collect_all)
    subparsers.add_parser("infer").set_defaults(func=infer.infer)
    subparsers.add_parser(
        "wdweb-stats", help="aggregate per-pair stats into wdweb/wikdict.sqlite3"
    ).set_defaults(func=wdweb.build_stats)

    # Subcommands with bespoke arguments keep their own registration.
    evaluate.add_subparsers(subparsers)
    precision_gold.add_subparsers(subparsers)

    search = subparsers.add_parser("search")
    search.add_argument("from_lang")
    search.add_argument("to_lang")
    search.add_argument("search_term")
    search.set_defaults(func=search_query)

    args = parser.parse_args()
    args.func(**vars(args))
