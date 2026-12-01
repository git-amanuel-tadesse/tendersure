"""Command line: tendersure <command> ...

  ingest      add a folder of workbooks (or a backup bank file) to the bank
              (data/bank.sqlite; only new or changed files are read), with
              their standing, and write the reports
  comments    comments stored as content (spec 22 D): list, add, import a
              client's rounds, switch on or off
  bank        what the bank holds by client; set a workbook's source, a
              client's record, add a category list, or read it all again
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


def _source(a, client=None) -> "flows.Source":
    return flows.Source(a.standing, a.round, a.date, a.note or "", client)


def cmd_ingest(a):
    flows.ingest(a.corpus, a.bank, a.out, _source(a))


def cmd_bank_show(a):
    for c in flows.bank_contents(a.bank):
        print(f"{c['code'] or '(no client)'}" + (f": {c['name']}" if c["name"] else "") +
              (f" (also {', '.join(c['aliases'])})" if c["aliases"] else ""))
        for w in c["workbooks"]:
            grades = {}
            for s in w["sheets"]:
                grades[s["grade"]] = grades.get(s["grade"], 0) + 1
            print(f"  workbook {w['hash'][:10]}  {w['standing'] or 'no standing'}  {w['round'] or ''}  {w['name']}"
                  f"  {len(w['sheets'])} sheets ({', '.join(f'{n} {g}' for g, n in grades.items())})")
        for l in c["lists"]:
            print(f"  list {l['id']}  {l['standing']}  {l['round'] or ''}  {l['name']}  {l['categories']} categories")


def _hash(a) -> str:
    """A workbook named by its hash, the start of it, or its file name."""
    found = [w["hash"] for c in flows.bank_contents(a.bank) for w in c["workbooks"]
             if w["hash"].startswith(a.workbook) or w["name"] == a.workbook]
    found = list(dict.fromkeys(found))
    if len(found) != 1:
        sys.exit(f"{'no' if not found else 'more than one'} workbook matches '{a.workbook}': "
                 "give its hash (tendersure bank show)")
    return found[0]


def cmd_bank_source(a):
    flows.set_workbook_source(_hash(a), a.standing, a.round, a.date, a.note, a.bank)
    print("source set")


def cmd_bank_reread(a):
    print(f"{flows.reread(a.bank)} sheets read again from the bank's stored workbooks, and graded")


def cmd_bank_client(a):
    rec = flows.set_client(a.code, a.name or "", a.alias or [], a.country, a.bank)
    print(f"{rec.code}: {rec.name}" + (f" (also {', '.join(rec.aliases)})" if rec.aliases else ""))


def cmd_bank_list(a):
    _need(a.file, "list file", "check the path; quote it if it contains spaces")
    got = flows.add_list(a.file, _source(a, a.client.upper()), a.tab or [], bank=a.bank)
    print(f"list {got['id']}: {got['categories']} categories" +
          (f" in {len(got['groups'])} groups" if got["groups"] else ""))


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


def cmd_comments_list(a):
    for c in flows.list_comments(a.client, a.bank):
        where = (c.client or "every client") + (f", job {c.job}" if c.job else "") + \
            (f", {c.pin.sheet}" + (f" / {c.pin.question}" if c.pin.question else "") if c.pin else "")
        print(f"{c.id}  {'on ' if c.on else 'off'}  {c.kind:8}  {c.about or 'both':8}  {where}  "
              f"[{c.said_by}{', ' + c.origin if c.origin else ''}]")
        print(f"    {c.text}")


def cmd_comments_add(a):
    pin = flows.Pin(a.sheet, a.question) if a.sheet else None
    c = flows.add_comment(flows.Comment(a.text, said_by=a.said_by, written_by=a.written_by or "", said_at=a.said_at,
                                        client=a.client, job=a.job, pin=pin,
                                        kind="specific" if a.specific else "pattern", origin=a.origin or "",
                                        about=a.about), a.bank)
    print(f"comment {c.id} added")


def cmd_comments_import(a):
    _need(a.file, "comments file", "one JSON object per line: text, said_by, client, origin...")
    print(f"{flows.import_comments(a.file, a.bank)} comments added")


def cmd_comments_switch(a):
    for cid in a.ids:
        flows.change_comment(cid, a.bank, on=a.what == "on")
    print(f"{len(a.ids)} switched {a.what}")


class _Print(logging.Handler):
    """The flows' report lines, printed as they come (to the stdout of the moment, so tests can capture it)."""

    def emit(self, record):
        print(record.getMessage())


def main(argv=None):
    P = flows.current()
    ap = argparse.ArgumentParser(prog="tendersure", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def source_args(p, standings, required=True):
        p.add_argument("--standing", choices=standings, required=required,
                       help="approved: the team's final; generated: our output, not yet approved; "
                            "past: work from before the tool" + ("; draft: the client's draft as written"
                                                                 if "draft" in standings else ""))
        p.add_argument("--round", help="the round the work belongs to, e.g. 2026 or 2026-2029")
        p.add_argument("--date", help="when the work was done, as known (YYYY-MM-DD or YYYY)")
        p.add_argument("--note")

    p = sub.add_parser("ingest", help="validate workbooks and add them to the bank, with their source")
    p.add_argument("corpus", help="folder of criteria workbooks (subfolders included), or a bank file (.sqlite) "
                                  "whose workbooks are brought back")
    source_args(p, flows.STANDINGS)
    p.add_argument("--bank", default=P.bank, help="the bank to add them to")
    p.add_argument("--out", default=P.reports)
    p.set_defaults(fn=cmd_ingest)

    p = sub.add_parser("bank", help="what the bank holds; its sources, client records and category lists")
    bank = p.add_subparsers(dest="what", required=True)
    q = bank.add_parser("show", help="by client: workbooks with standing and grades, category lists")
    q.set_defaults(fn=cmd_bank_show)
    q = bank.add_parser("source", help="correct a workbook's source")
    q.add_argument("workbook", help="its hash (or the start of it) or its file name, as bank show prints")
    source_args(q, flows.STANDINGS, required=False)
    q.set_defaults(fn=cmd_bank_source)
    q = bank.add_parser("reread", help="read every stored workbook again (after the reader learned something new)")
    q.set_defaults(fn=cmd_bank_reread)
    q = bank.add_parser("client", help="a client's record: its full name and other names (privacy hides them all)")
    q.add_argument("code")
    q.add_argument("--name", help="the full name, e.g. 'Ethiopian Red Cross Society'")
    q.add_argument("--alias", action="append", help="another way it is written (repeat for each)")
    q.add_argument("--country")
    q.set_defaults(fn=cmd_bank_client)
    q = bank.add_parser("list", help="add a category list as written, with its client and source")
    q.add_argument("file", help=".xlsx or .csv")
    q.add_argument("--client", required=True)
    q.add_argument("--tab", action="append", help="a tab read as part of the list (repeat; default: the first "
                                                  "tab with a list)")
    source_args(q, flows.LIST_STANDINGS)
    q.set_defaults(fn=cmd_bank_list)
    for q in bank.choices.values():
        q.add_argument("--bank", default=P.bank)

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

    p = sub.add_parser("comments", help="comments stored as content: what the team asked, in its words")
    com = p.add_subparsers(dest="what", required=True)
    q = com.add_parser("list", help="every comment, or a client's and those for every client")
    q.add_argument("--client")
    q.set_defaults(fn=cmd_comments_list)
    q = com.add_parser("add", help="add a comment in its words")
    q.add_argument("text")
    q.add_argument("--said-by", default="team", help="the client, or a team member")
    q.add_argument("--written-by")
    q.add_argument("--said-at", help="when it was said (YYYY-MM-DD)")
    q.add_argument("--client", help="none: every client")
    q.add_argument("--specific", action="store_true", help="this job only (needs --job)")
    q.add_argument("--job", help="the exercise id")
    q.add_argument("--sheet", help="pin it to a sheet, by its code")
    q.add_argument("--question", help="and to a question, by its wording")
    q.add_argument("--origin", help="the round or document it came from")
    q.add_argument("--about", choices=["criteria", "list", ""], default="",
                   help="the deliverable it is about (default: both)")
    q.set_defaults(fn=cmd_comments_add)
    q = com.add_parser("import", help="add comments typed once, one JSON object per line")
    q.add_argument("file")
    q.set_defaults(fn=cmd_comments_import)
    for what in ("on", "off"):
        q = com.add_parser(what, help=f"switch comments {what}")
        q.add_argument("ids", nargs="+")
        q.set_defaults(fn=cmd_comments_switch)
    for q in com.choices.values():
        q.add_argument("--bank", default=P.bank)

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
