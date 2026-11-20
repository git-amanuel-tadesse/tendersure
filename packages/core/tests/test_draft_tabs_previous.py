"""Spec 18: a draft over several tabs, sub-category lines, and the client's previous list.

The workbooks are synthetic, laid out as Amref's (2026-11-04): a hidden empty
first tab, a "serial" header, a heading not in capitals, numbers left inside
descriptions, dash lines under a category, and last round's results with
suppliers under each category header."""

import openpyxl
import pytest

from tendersure import drafts as rf
from tendersure import flows
from tendersure.previous import read_previous

GOODS = [("Catagory list title, not a header", None),
         ("serial", "List of Item Catagories"),
         (1, "Supply of general stationeries and tonners"),
         (2, "Provision of event management services such as conferences"),
         (None, "ICT"),
         (3, "Supply of mobile phones, tablets, and related accessories"),
         (None, "Engineering"),
         (4, "Repair, renovation and construction of buildings- Grade 5 and above"),
         (5, "3\xa0Provision of Strategic Communications & Campaigns")]
CONSULTANCY = [("serial", "List of Item Catagories"),
               (1, "Project/Programme research evaluations"),
               (None, "\xa0Provision of Project-Based Consultancy Services"),
               (None, "–\xa0Feasibility Study and Assessment"),
               (None, "–\xa0Market Survey"),
               (2, "Provision of event management and coordination services"),
               (3, "Artistic Works, Layout Designs & Illustrations"),
               (None, "Visual graphics and illustration of training manuals for the field teams"),
               (4, "Artistic Works, Layout Designs & Illustrations")]
SUPPLIERS = ["WEBZONE TRADING PLC", "Hey Trading One Member PLC", "ACME Consult PLC"]


def _tab(ws, rows):
    for r, (a, b) in enumerate(rows, 1):
        ws.cell(r, 1, a)
        ws.cell(r, 2, b)


def _amref_like(path):
    wb = openpyxl.Workbook()
    wb.active.title = "CoverP"
    wb.active.sheet_state = "hidden"
    _tab(wb.create_sheet("Catagory for Goods and services"), GOODS)
    _tab(wb.create_sheet("Catagory for Consultancy"), CONSULTANCY)
    ws = wb.create_sheet("Prequalified Suppl. goods &serv")              # code headers, suppliers under them
    for row in [(None, "Amref Health Africa in Ethiopia"), (None, "Preliminary Evaluation"), ("serial", "Supplier"),
                (None, "G/001/2025-2026 / Supply of general stationeries (17)"), (1, SUPPLIERS[0]),
                (None, SUPPLIERS[1]),                                     # a supplier row without a number
                (None, "S/018/2025-2026 / Hire of mobile toilets (1)"), (1, SUPPLIERS[0]),
                (None, "S/024/2025-2026 / Provision of taxi services (2)"), (1, SUPPLIERS[1]),
                (None, "NCS / No category Selected (76)"), (1, "Someone Without A Category")]:
        ws.append(list(row))
    ws = wb.create_sheet("Prequalified_Consultant")                      # merged headers above the suppliers
    ws.append([None, "Amref Health Africa in Ethiopia"])
    ws.append([None, "Supplier Name", "Score", None, "Email", "Phone", "Location"])
    for name in ("Event management and coordination", "Statisticians", "Statisticians"):
        ws.append([name])
        ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=7)
        ws.append([1, SUPPLIERS[2], 50, None, "info@acme.example", "+251900000000", "Addis Ababa"])
    wb.save(path)
    return str(path)


TABS = ["Catagory for Goods and services", "Catagory for Consultancy"]


@pytest.fixture
def book(tmp_path):
    return _amref_like(tmp_path / "amref.xlsx")


# --- A. reading the draft ---------------------------------------------------------------

def test_a_serial_header_a_hidden_tab_and_a_heading_in_lower_case(book):
    drafts = rf.read_draft(book)                     # no tab named: the hidden CoverP is skipped
    assert [d.id for d in drafts] == ["1", "2", "3", "4", "5"]
    assert [d.group for d in drafts] == [None, None, "ICT", "Engineering", "Engineering"]
    with pytest.raises(ValueError, match="hidden"):
        rf.read_draft(book, "CoverP")
    assert flows.draft_tabs(book) == TABS + ["Prequalified Suppl. goods &serv", "Prequalified_Consultant"]


@pytest.mark.parametrize("head", ["Serial", "S.No", "Sr. No", "Serial No", "No."])
def test_number_column_headers(tmp_path, head):
    wb = openpyxl.Workbook()
    wb.active.append([head, "Category Code", "Category Description"])
    wb.active.append([1, "G1", "Supply of stationery"])
    wb.save(tmp_path / "d.xlsx")
    assert [(d.id, d.description) for d in rf.read_draft(str(tmp_path / "d.xlsx"))] == [("1", "Supply of stationery")]


# --- B. several tabs, one draft -----------------------------------------------------------


def test_the_flow_says_which_tab_is_missing(book):
    with pytest.raises(flows.FlowError, match="no tab"):
        flows.read_draft(book, ["Nope"])


# --- C. sub-category lines ------------------------------------------------------------------

def test_dash_lines_and_the_line_above_them_are_sub_categories(book):
    by = {d.id: d for d in rf.read_draft(book, TABS[1])}
    assert by["1"].sub_categories == ["Provision of Project-Based Consultancy Services",
                                      "Feasibility Study and Assessment", "Market Survey"]
    assert sorted(by) == ["1", "2", "3", "4", "r8"]           # no line from the sub-category rows
    assert by["r8"].notes == [rf.UNPLACED]                    # neither a heading nor a sub-category


# --- D. the client's previous list -----------------------------------------------------------

def test_the_previous_list_is_category_names_only(book):
    p = read_previous(book, label="2025-2026")
    assert p.tabs == ["Prequalified Suppl. goods &serv", "Prequalified_Consultant"]
    assert p.names == ["Supply of general stationeries", "Hire of mobile toilets", "Provision of taxi services",
                       "Event management and coordination", "Statisticians"]
    assert not any(s.lower() in " ".join(p.names).lower() for s in SUPPLIERS + ["No category", "Amref"])


def test_a_draft_layout_tab_can_be_the_previous_list(book):
    p = read_previous(book, ["Catagory for Consultancy"])
    assert p.names[:2] == ["Project/Programme research evaluations", "Provision of event management and coordination services"]


# --- spec 19: what Amref's first proposal showed ---------------------------------------------


def test_abbreviations_stay_lower_case():
    assert rf.title_case("Supply of materials, i.e. cement (e.g. pumps, etc.)") == \
        "Supply of Materials, i.e. Cement (e.g. Pumps, etc.)"
