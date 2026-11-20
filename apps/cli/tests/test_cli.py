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
    main(["ingest", str(corpus), "--bank", str(bank), "--out", str(tmp_path / "reports")])
    out = capsys.readouterr().out
    assert bank.exists() and "validation_report.xlsx" in out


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
