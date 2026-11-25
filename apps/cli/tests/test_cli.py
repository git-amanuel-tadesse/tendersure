"""The CLI is arguments in, flows out: each command reaches its flow, the
flow's lines are printed, and failures become exit codes."""

import hashlib
import subprocess
from pathlib import Path
import sys

import pytest

from tendersure_cli import main


def test_ingest_prints_the_flows_lines_and_fills_the_bank(corpus, tmp_path, capsys):
    bank = tmp_path / "bank.sqlite"
    main(["ingest", str(corpus), "--standing", "past", "--round", "2026", "--bank", str(bank),
          "--out", str(tmp_path / "reports")])
    out = capsys.readouterr().out
    assert bank.exists() and "validation_report.xlsx" in out
    with pytest.raises(SystemExit):
        main(["ingest", str(corpus), "--bank", str(bank)])                # the standing is required


def test_the_bank_command_shows_and_sets_its_records(corpus, tmp_path, capsys):
    import openpyxl
    bank = str(tmp_path / "bank.sqlite")
    main(["ingest", str(corpus), "--standing", "generated", "--bank", bank, "--out", str(tmp_path / "reports")])
    capsys.readouterr()
    main(["bank", "source", "AAA.xlsx", "--standing", "approved", "--note", "the team's", "--bank", bank])
    main(["bank", "client", "aaa", "--name", "Alpha Aid", "--alias", "Alpha", "--bank", bank])
    wb = openpyxl.Workbook()
    wb.active.append(["#", "Category Description"])
    wb.active.append([1, "Supply of Office Stationery and Toners"])
    wb.save(tmp_path / "list.xlsx")
    main(["bank", "list", str(tmp_path / "list.xlsx"), "--client", "AAA", "--standing", "draft", "--bank", bank])
    main(["bank", "reread", "--bank", bank])
    assert "4 sheets read again" in capsys.readouterr().out
    main(["bank", "show", "--bank", bank])
    out = capsys.readouterr().out
    assert "AAA: Alpha Aid (also Alpha)" in out and "approved" in out and "AAA.xlsx" in out
    assert "draft" in out and "list.xlsx  1 categories" in out and "generated" in out      # BBB stays generated
    with pytest.raises(SystemExit) as e:
        main(["bank", "source", "nothing.xlsx", "--standing", "past", "--bank", bank])
    assert "no workbook matches" in str(e.value.code)


def test_check_exits_1_on_errors_and_never_changes_the_workbook(corpus, tmp_path, capsys):
    workbook = Path(corpus) / "AAA.xlsx"
    before = hashlib.sha1(workbook.read_bytes()).hexdigest()
    with pytest.raises(SystemExit) as e:
        main(["check", str(workbook), "--client", "AAA", "--out", str(tmp_path / "r.xlsx")])
    assert e.value.code == 1 and "check: " in capsys.readouterr().out
    assert (tmp_path / "r.xlsx").exists()
    assert hashlib.sha1(workbook.read_bytes()).hexdigest() == before


def test_a_missing_input_becomes_the_exit_message(tmp_path):
    with pytest.raises(SystemExit) as e:
        main(["check", str(tmp_path / "none.xlsx")])
    assert str(e.value.code).startswith("workbook not found")
    with pytest.raises(SystemExit) as e:
        main(["categories", str(tmp_path / "none.pdf"), "--client", "AAA"])
    assert str(e.value.code).startswith("notice PDF not found")


def test_the_tendersure_command_is_installed_and_names_what_is_paused():
    done = subprocess.run([sys.executable, "-m", "tendersure_cli", "--help"], capture_output=True, text=True)
    assert done.returncode == 0 and "usage: tendersure" in done.stdout
    assert all(c in done.stdout for c in ("ingest", "categories", "check"))
    assert "being rebuilt" in done.stdout and "generate" not in done.stdout.split("Building")[0]


def test_comments_are_added_imported_listed_and_switched(tmp_path, capsys):
    import json
    bank = str(tmp_path / "bank.sqlite")
    main(["comments", "add", "Marks appear in two columns", "--origin", "template rules", "--bank", bank])
    f = tmp_path / "aaa.jsonl"
    f.write_text(json.dumps({"text": "Use PO, not LPO", "said_by": "AAA", "client": "AAA", "origin": "round 1"}))
    main(["comments", "import", str(f), "--bank", bank])
    main(["comments", "add", "Drop shareholder 2", "--client", "AAA", "--specific", "--job", "aaa-2026",
          "--sheet", "AAA-ET-2026-001", "--bank", bank])
    capsys.readouterr()
    main(["comments", "list", "--client", "AAA", "--bank", bank])
    out = capsys.readouterr().out
    assert "every client" in out and "Use PO, not LPO" in out and "job aaa-2026, AAA-ET-2026-001" in out
    cid = out.split()[0]
    main(["comments", "off", cid, "--bank", bank])
    main(["comments", "list", "--bank", bank])
    assert capsys.readouterr().out.count(" off ") == 1
    with pytest.raises(SystemExit) as e:
        main(["comments", "add", "here only", "--specific", "--bank", bank])
    assert "one job" in str(e.value.code)
