"""Command line: tendersure <command> ...

  ingest      add a folder of workbooks to the bank (data/bank.sqlite; only
              new or changed files are read) and write the reports
  categories  extract the category table from a prequalification notice PDF
  check       check a workbook (the platform's rules, the template, codes;
              exit 1 on errors)

Building criteria and shaping a category list are being rebuilt (spec 22):
they return with the new brain.

Arguments in, flows out: every step is a tendersure.flows function; this
module only parses arguments, prints the flows' report lines and sets the
exit code.
"""

import argparse
import logging
import os
import sys

from tendersure import flows


def _need(path: str, what: str, how: str):
    if path and not os.path.exists(path):
        sys.exit(f"{what} not found: {path}\n  {how}")


def cmd_ingest(a):
    flows.ingest(a.corpus, a.bank, a.out)


def cmd_categories(a):
    _need(a.pdf, "notice PDF", "check the path; quote it if it contains spaces")
    flows.extract_categories(a.pdf, a.client, a.out, a.version, a.engine, a.diff, flows.Model(a.model))


def cmd_check(a):
    """Check a workbook; never writes to it. Exit 1 on errors."""
    _need(a.workbook, "workbook", "check the path; quote it if it contains spaces")
    _need(a.categories, "categories file", "give the categories table the workbook was built from")
    _need(a.against, "generated workbook", "give the workbook as it was generated")
    if flows.check(a.workbook, a.client, a.categories, a.against, a.out).errors:
        sys.exit(1)


class _Print(logging.Handler):
    """The flows' report lines, printed as they come (to the stdout of the moment, so tests can capture it)."""

    def emit(self, record):
        print(record.getMessage())


def main(argv=None):
    P = flows.current()
    ap = argparse.ArgumentParser(prog="tendersure", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("ingest", help="validate a corpus and build the bank")
    p.add_argument("corpus", help="folder of criteria workbooks (subfolders included)")
    p.add_argument("--bank", default=P.bank, help="the bank to add them to")
    p.add_argument("--out", default=P.reports)
    p.set_defaults(fn=cmd_ingest)

    p = sub.add_parser("categories", help="extract categories from a notice PDF")
    p.add_argument("pdf")
    p.add_argument("--client", required=True)
    p.add_argument("--version", help="label for this revision of the notice, e.g. 2026-09-ext")
    p.add_argument("--out", default="categories.csv", help=".csv or .json")
    p.add_argument("--diff", help="earlier extraction to compare against")
    p.add_argument("--engine", choices=["layout", "llm", "both"], default="layout",
                   help="layout: table geometry, no network; "
                        "llm: a model reads the PDF, code verifies every word against it; "
                        "both: run both and reconcile")
    p.add_argument("--model", help="model id for --engine llm/both (default: $TENDERSURE_MODEL)")
    p.set_defaults(fn=cmd_categories)

    p = sub.add_parser("check", help="check a workbook (never changes it; exit 1 on errors)")
    p.add_argument("workbook")
    p.add_argument("--client", help="client code, e.g. ERCS: codes must carry it, other clients' names are flagged")
    p.add_argument("--categories", help="the categories table: each category must have its sheet")
    p.add_argument("--against", help="the generated workbook: what changed since is listed")
    p.add_argument("--out", help="the report workbook (default reports/<name>_check.xlsx)")
    p.set_defaults(fn=cmd_check)

    a = ap.parse_args(argv)
    handler = _Print()
    flows.log.addHandler(handler)
    flows.log.setLevel(logging.INFO)
    flows.log.propagate = False
    try:
        a.fn(a)
    except (flows.LLMError, flows.PrivacyError) as e:
        sys.exit(f"model step stopped: {e}")
    except flows.FlowError as e:
        sys.exit(str(e))
    finally:
        flows.log.removeHandler(handler)


if __name__ == "__main__":
    main()
