"""The bank holds all past work, with sources (spec 22 A2): each workbook's standing and round, each sheet's
country, group and grade, category lists, and client records that privacy and the check read. Synthetic
workbooks only; no client data."""

import shutil

import openpyxl
import pytest

from tendersure import flows
from tendersure.check import check_workbook
from tendersure.parser import normalise, parse_workbook
from tendersure.privacy import Anonymiser
from tendersure.store import BankStore, Source


def _ingest(corpus, tmp_path, standing="past", bank=None, **kw):
    bank = bank or str(tmp_path / "bank.sqlite")
    flows.ingest(str(corpus), bank, str(tmp_path / "reports"), Source(standing, **kw))
    return bank


def _workbooks(bank):
    return {w["name"]: w for c in BankStore(bank).contents() for w in c["workbooks"]}


def test_every_workbook_and_sheet_carries_its_source_and_grade(corpus, tmp_path):
    bank = _ingest(corpus, tmp_path, "past", round="2026", date="2026-03", note="from the shared drive")
    by_client = {c["code"]: c for c in BankStore(bank).contents()}
    assert set(by_client) == {"AAA", "BBB"}
    aaa = by_client["AAA"]["workbooks"][0]
    assert (aaa["standing"], aaa["round"], aaa["date"], aaa["note"]) == ("past", "2026", "2026-03", "from the shared drive")
    assert [s["code"] for s in aaa["sheets"]] == ["AAA-ET-2026-001", "AAA-ET-2026-002", "AAA-ET-2026-003"]
    assert all(s["country"] == "ET" and s["grade"] and s["questions"] > 0 for s in aaa["sheets"])
    with pytest.raises(flows.FlowError, match="standing"):
        flows.ingest(str(corpus), bank, str(tmp_path / "reports"), Source("final"))


def test_the_teams_approved_copy_wins_over_our_generated_one(corpus, tmp_path):
    bank = _ingest(corpus, tmp_path, "generated")
    team = tmp_path / "team"
    team.mkdir()
    shutil.copy(corpus / "AAA.xlsx", team / "AAA final.xlsx")
    wb = openpyxl.load_workbook(team / "AAA final.xlsx")
    wb.properties.title = "edited by the team"            # other bytes, same sheets
    wb.save(team / "AAA final.xlsx")
    flows.ingest(str(team), bank, str(tmp_path / "reports"), Source("approved"))
    sheets = {s["name"]: s for w in _workbooks(bank).values() for s in w["sheets"]}
    assert sheets["AAA-ET-2026-001 [AAA final]"]["grade"] != "superseded"
    assert sheets["AAA-ET-2026-001"]["grade"] == "superseded"
    # the team says our copy was approved after all, and theirs is the past: the grades follow
    flows.set_workbook_source(_workbooks(bank)["AAA final.xlsx"]["hash"], standing="past", bank=bank)
    flows.set_workbook_source(_workbooks(bank)["AAA.xlsx"]["hash"], standing="approved", bank=bank)
    sheets = {s["name"]: s for w in _workbooks(bank).values() for s in w["sheets"]}
    assert sheets["AAA-ET-2026-001"]["grade"] != "superseded"
    assert sheets["AAA-ET-2026-001 [AAA final]"]["grade"] == "superseded"
    with pytest.raises(flows.FlowError):
        flows.set_workbook_source("nope", standing="past", bank=bank)


def test_a_backup_bank_is_brought_back_from_its_stored_bytes(corpus, tmp_path):
    backup = _ingest(corpus, tmp_path, bank=str(tmp_path / "backup.sqlite"))
    for f in corpus.glob("*.xlsx"):
        f.unlink()                                           # the original files are gone
    bank = str(tmp_path / "new.sqlite")
    r = flows.ingest(str(backup), bank, str(tmp_path / "reports"), Source("past", note="restored"))
    assert (r.added, r.sheets) == (2, 4)
    assert {w["note"] for w in _workbooks(bank).values()} == {"restored"}
    store = BankStore(bank)
    assert store.template(store.load_sheets()[0])            # styling still comes from the bank alone


def test_the_kenya_columns_are_kept_as_written(corpus, tmp_path):
    wb = openpyxl.load_workbook(corpus / "AAA.xlsx")
    ws = wb["AAA-ET-2026-001"]
    hdr = next(r for r in range(1, 10) if ws.cell(r, 2).value == "Section")
    col = max(c for c in range(2, 30) if ws.cell(hdr, c).value) + 1
    ws.cell(hdr, col, "Verify Against")
    ws.cell(hdr + 3, col, "TL")
    wb.save(corpus / "AAA.xlsx")
    row = next(r for s in parse_workbook(str(corpus / "AAA.xlsx")) if s.name == "AAA-ET-2026-001"
               for r in s.rows if r.excel_row == hdr + 3)
    assert row.verify_against == "TL"
    assert not [f for f in check_workbook(str(corpus / "AAA.xlsx")) if f.rule == "KENYA-COLUMN"]


def test_a_clients_record_is_what_privacy_and_the_check_know(corpus, tmp_path):
    before = flows.current()
    flows.use(flows.Paths(str(tmp_path / "home")))
    try:
        _ingest(corpus, tmp_path, bank=flows.current().bank)
        text = "Are you a current supplier of Zeta Relief Agency?"
        assert "Zeta" in Anonymiser("AAA").anonymise(text)               # unknown name: nothing to hide
        rec = flows.set_client("bbb", "Zeta Relief Agency", ["Zeta Relief"], "et")
        assert (rec.code, rec.name, rec.aliases, rec.country) == ("BBB", "Zeta Relief Agency", ["Zeta Relief"], "ET")
        out = Anonymiser("AAA").anonymise(text)
        assert "Zeta" not in out and "[CLIENT-" in out
        assert normalise(text) == normalise("Are you a current supplier of AAA?")
        wb = openpyxl.load_workbook(corpus / "AAA.xlsx")
        ws = wb["AAA-ET-2026-001"]
        hdr = next(r for r in range(1, 10) if ws.cell(r, 2).value == "Section")
        ws.cell(hdr + 2, 4, "Have you worked for Zeta Relief before?")
        wb.save(corpus / "AAA.xlsx")
        found = [f for f in check_workbook(str(corpus / "AAA.xlsx"), "AAA") if f.rule == "OTHER-CLIENT"]
        assert found and "Zeta Relief" in found[0].message
        with pytest.raises(flows.FlowError):
            flows.set_client("not a code!")
        assert {c["code"]: c["name"] for c in flows.bank_contents()}["BBB"] == "Zeta Relief Agency"
    finally:
        flows.use(before)


def _list_file(path, rows, codes=True):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["#", "Category Description", "SUB-CATEGORY"] + (["QED CODES"] if codes else []))
    for r in rows:
        ws.append(r)
    wb.save(path)
    return str(path)


def test_category_lists_are_stored_with_their_source_and_give_sheets_their_group(corpus, tmp_path):
    bank = _ingest(corpus, tmp_path)
    f = _list_file(tmp_path / "AAA list.xlsx", [
        ["GENERAL", None, None, None],
        [1, "Supply of Office Stationery and Toners", None, "G0003"],
        [2, "Supply of Electronics and Home Appliances", None, "G0028, G0095"],
        ["SERVICES", None, None, None],
        [3, "Provision of Security and Guarding Services", "Guards", "S0001"]])
    got = flows.add_list(f, Source("approved", round="2026", client="aaa"), bank=bank)
    assert (got["categories"], got["groups"]) == (3, ["GENERAL", "SERVICES"])
    items = flows.list_items(got["id"], bank=bank)
    assert [(i["id"], i["group"], i["codes"]) for i in items] == [
        ("1", "GENERAL", ["G0003"]), ("2", "GENERAL", ["G0028", "G0095"]), ("3", "SERVICES", ["S0001"])]
    assert items[2]["sub_categories"] == ["Guards"]
    groups = {s.code: s.group for s in BankStore(bank).load_sheets("AAA")}
    assert groups == {"AAA-ET-2026-001": "GENERAL", "AAA-ET-2026-002": "GENERAL", "AAA-ET-2026-003": "SERVICES"}
    aaa = next(c for c in BankStore(bank).contents() if c["code"] == "AAA")
    assert [(l["standing"], l["round"], l["categories"]) for l in aaa["lists"]] == [("approved", "2026", 3)]
    assert aaa["workbooks"][0]["sheets"][2]["group"] == "SERVICES"
    # category numbers change between rounds: a sheet of another round takes no group from this list
    flows.set_workbook_source(aaa["workbooks"][0]["hash"], round="2027", bank=bank)
    assert {s.code: s.group for s in BankStore(bank).load_sheets("AAA")}["AAA-ET-2026-003"] is None
    flows.set_workbook_source(aaa["workbooks"][0]["hash"], round="2026", bank=bank)
    assert {s.code: s.group for s in BankStore(bank).load_sheets("AAA")}["AAA-ET-2026-003"] == "SERVICES"
    # the same file again replaces it; a client's draft is kept beside it
    again = flows.add_list(f, Source("approved", client="AAA"), bank=bank)
    draft = flows.add_list(_list_file(tmp_path / "draft.xlsx", [[1, "Stationery", None]], codes=False),
                           Source("draft", client="AAA"), bank=bank)
    aaa = next(c for c in BankStore(bank).contents() if c["code"] == "AAA")
    assert [l["id"] for l in aaa["lists"]] == [again["id"], draft["id"]]
    flows.set_list_source(draft["id"], note="as Amref sent it", bank=bank)
    flows.remove_list(again["id"], bank=bank)
    aaa = next(c for c in BankStore(bank).contents() if c["code"] == "AAA")
    assert [(l["standing"], l["note"]) for l in aaa["lists"]] == [("draft", "as Amref sent it")]
    with pytest.raises(flows.FlowError, match="client"):
        flows.add_list(f, Source("approved"), bank=bank)
    with pytest.raises(flows.FlowError):
        flows.list_items(999, bank=bank)


def test_reading_again_keeps_every_source(corpus, tmp_path):
    bank = _ingest(corpus, tmp_path, "approved", round="2026")
    before = _workbooks(bank)
    assert flows.reread(bank) == 4
    after = _workbooks(bank)
    assert {n: (w["standing"], w["round"], len(w["sheets"])) for n, w in after.items()} == \
           {n: (w["standing"], w["round"], len(w["sheets"])) for n, w in before.items()}
    assert all(s["grade"] for w in after.values() for s in w["sheets"])


def test_a_sheet_renamed_in_the_bank_is_still_written_from_its_own_tab(corpus, tmp_path):
    from tendersure.plan import Target, from_sheet
    from tendersure.similarity import Match
    from tendersure.writer import Writer
    bank = _ingest(corpus, tmp_path, "past")
    twin = tmp_path / "twin"
    twin.mkdir()
    shutil.copy(corpus / "AAA.xlsx", twin / "AAA again.xlsx")
    wb = openpyxl.load_workbook(twin / "AAA again.xlsx")
    wb.properties.title = "another file"
    wb.save(twin / "AAA again.xlsx")
    flows.ingest(str(twin), bank, str(tmp_path / "reports"), Source("approved"))
    store = BankStore(bank)
    s = next(x for x in store.load_sheets() if x.name == "AAA-ET-2026-001 [AAA again]")
    assert s.tab == "AAA-ET-2026-001"
    plan = from_sheet(Match(s, 1, 1), Target("CCC-ET-2027-001", s.description, "CCC"))
    out = Writer(template_loader=store.template).write([plan], str(tmp_path / "out.xlsx"))
    assert openpyxl.load_workbook(out).sheetnames == ["CCC-ET-2027-001"]
