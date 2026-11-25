import json
import re

import openpyxl
import pytest

from tendersure.categories import _split_sub_categories, category_kind
from tendersure.flows import load_corpus
from tendersure.parser import parse_workbook
from tendersure.llm import LLMError, OpenRouterLLM, SchemaError, check_schema
from tendersure.category_llm import LLMExtractor, reconcile, verify
from tendersure.categories import Category
from tendersure.validate import validate_sheet

from tendersure.testing import GENERIC, TAIL, tech, write_sheet


# --- parser and validator ------------------------------------------------------

def test_parses_synthetic_corpus(corpus):
    sheets = load_corpus(str(corpus))
    assert len(sheets) == 4
    s = next(s for s in sheets if s.name == "AAA-ET-2026-001")
    assert s.client == "AAA" and s.description.startswith("Supply of Office")
    assert validate_sheet(s) == []


def test_reads_fields_by_header_in_the_21_column_layout(tmp_path):
    from tendersure.schema import LAYOUT
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.cell(2, 2, "NNN_2027_001: Supply of ICT Equipment")
    for i, (_, label) in enumerate(LAYOUT):
        ws.cell(4, 2 + i, label)
    row = {"section": "Eligibility", "sub_section": "N/A", "criteria": "Please attach a valid Trade license",
           "marks": 0, "eligibility": True, "compliance": 0, "archive_short_name": "Trade License",
           "acronym": "TL", "answer_type": 5, "mandatory": True, "compliance_attach": True,
           "gate_question": True, "applies_to": "Sole Proprietor, Share Company"}
    col = {f: 2 + i for i, (f, _) in enumerate(LAYOUT)}
    for f, v in row.items():
        ws.cell(5, col[f], v)
    ws.cell(5, col["system"], 7)            # System sits in G here, where 14-column sheets have Compliance
    path = tmp_path / "new.xlsx"
    wb.save(path)

    r = parse_workbook(str(path))[0].rows[0]
    assert (r.marks, r.system, r.compliance) == (0, 7, 0)
    assert r.eligibility and r.compliance_attach and not r.attachment
    assert (r.archive_short_name, r.acronym, r.answer_type) == ("Trade License", "TL", 5)
    assert r.gate_question and r.applies_to == "Sole Proprietor, Share Company"


def test_unknown_header_labels_fall_back_to_14_column_positions(tmp_path):
    wb = openpyxl.Workbook()
    write_sheet(wb.active, "AAA-ET-2026-009", "Test", GENERIC + TAIL, "AAA")
    for c in range(3, 16):
        wb.active.cell(4, c, f"col {c}")    # only "Section" survives, so the sheet is still found
    wb.save(tmp_path / "odd.xlsx")
    r = next(r for r in parse_workbook(str(tmp_path / "odd.xlsx"))[0].rows if r.criteria == "Attach TIN certificate")
    assert (r.answer_type, r.archive_short_name, r.compliance_attach) == (5, "TIN", True)


def test_validator_catches_silent_and_arithmetic_errors(tmp_path):
    rows = GENERIC + tech("goods") + TAIL
    rows = [list(r) for r in rows]
    rows[6][8] = 5                      # 'Insert TIN number' coded as upload
    rows[3][8] = 1                      # 'Attach evidence of office' coded as text
    rows[11][13] = "0,15"               # years in business: best score 15, row worth 20
    wb = openpyxl.Workbook()
    write_sheet(wb.active, "AAA-ET-2026-009", "Test", [tuple(r) for r in rows], "AAA")
    ws = wb.active
    ws.cell(9, 5, 999)                  # first subtotal: wrong
    ws.cell(9, 2).value = None          # ... and its label moved to the Criteria column
    ws.cell(9, 4, "Sub Total")
    wb.save(tmp_path / "x.xlsx")
    s = parse_workbook(str(tmp_path / "x.xlsx"))[0]
    rules = {f.rule for f in validate_sheet(s)}
    assert {"AT-ASKS-TEXT", "AT-TEXT-SAYS-ATTACH", "OPT-MAX-MARKS", "SUM-ROWS", "SUM-LABEL-COLUMN"} <= rules
    assert all(r.criteria != "Sub Total" for r in s.rows)


def test_country_code_is_not_a_client(tmp_path):
    wb = openpyxl.Workbook()
    write_sheet(wb.active, "ET-2026_016", "Research", GENERIC + TAIL, "X")
    wb.save(tmp_path / "x.xlsx")
    s = parse_workbook(str(tmp_path / "x.xlsx"))[0]
    assert s.client is None
    assert "ID-NO-CLIENT" in {f.rule for f in validate_sheet(s)}


# --- generation ----------------------------------------------------------------


# --- writer --------------------------------------------------------------------


# --- model access (no network) -----------------------------------------------

def _no_brief(payload):
    """A canned sheet proposal answers as a model does without a client's
    brief (spec 07): nothing from the brief, nothing left unapplied."""
    if isinstance(payload, dict) and {"drop", "reword", "add", "drafts"} <= set(payload):
        payload = {**payload, "brief_not_applied": payload.get("brief_not_applied", [])}
        for k in ("drop", "reword", "add", "drafts"):
            payload[k] = [{"from_brief": False, **x} for x in payload[k]]
    return payload


class FakeTransport:
    """Stands in for OpenRouter: records requests, replies with a canned payload."""

    def __init__(self, payload, model_used=None, finish="stop", raw=None):
        self.payload, self.model_used, self.finish, self.raw = _no_brief(payload), model_used, finish, raw
        self.calls = []

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, body))
        text = self.raw if self.raw is not None else json.dumps(self.payload)
        return {"model": self.model_used or body["model"],
                "choices": [{"finish_reason": self.finish, "message": {"content": text}}]}


SCHEMA = {"type": "object", "properties": {"n": {"type": "integer"}, "k": {"type": "string", "enum": ["a", "b"]}},
          "required": ["n", "k"]}


@pytest.mark.parametrize("model", ["anthropic/claude-opus-5.5", "google/gemini-4-argon"])
def test_switching_provider_is_one_string(model):
    t = FakeTransport({"n": 1, "k": "a"})
    llm = OpenRouterLLM(model=model, fallbacks=["openai/gpt-5"], transport=t)
    assert llm.complete_json("sys", "hi", SCHEMA, "x") == {"n": 1, "k": "a"}
    url, headers, body = t.calls[0]
    assert url.endswith("/chat/completions") and body["model"] == model
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert body["models"] == ["openai/gpt-5"]
    assert body["provider"]["data_collection"] == "deny" and body["provider"]["zdr"] is True
    assert llm.last_model == model


def test_prompt_json_mode_and_fenced_reply():
    t = FakeTransport(None, raw='Here you go:\n```json\n{"n": 2, "k": "b"}\n```')
    llm = OpenRouterLLM(model="some/model", json_mode="prompt", transport=t)
    assert llm.complete_json("sys", "hi", SCHEMA, "x") == {"n": 2, "k": "b"}
    body = t.calls[0][2]
    assert "response_format" not in body and "JSON Schema" in body["messages"][0]["content"]


def test_replies_are_checked_not_trusted():
    with pytest.raises(SchemaError):
        OpenRouterLLM(model="m", transport=FakeTransport({"n": "1", "k": "c"})).complete_json("s", "p", SCHEMA, "x")
    with pytest.raises(LLMError):
        OpenRouterLLM(model="m", transport=FakeTransport({"n": 1, "k": "a"}, finish="length")).complete_json("s", "p", SCHEMA, "x")
    assert check_schema({"n": True, "k": "a"}, SCHEMA) == ["$.n: expected integer, got bool"]


# --- model-assisted category extraction ----------------------------------------

def _cats():
    return [Category(1, "Supply of Stationery and Toners", "GENERAL", ["Supply of office Stationery"]),
            Category(2, "Supply of Electronics/ Home Appliances (TVs, Fridges)", "GENERAL"),
            Category(3, "Provision of Catering Services", "HOSPITALITY")]


VOCAB = {t for c in _cats() for t in re.findall(r"[a-z0-9]+", (c.description + " " + " ".join(c.sub_categories)
                                                                + " " + c.group).lower())}


def test_verify_flags_words_not_in_the_pdf():
    cats = _cats()
    cats[1] = Category(2, "Supply of Electronics and Home Appliances (TVs, Refrigerators)", "GENERAL")
    del cats[2]
    issues = verify(cats + [Category(4, "Provision of Catering Services", "HOSPITALITY")], VOCAB)
    msgs = [(i.kind, i.number, i.message) for i in issues]
    assert ("sequence", None, "missing category numbers: [3]") in msgs
    assert any(k == "unverified" and n == 2 and "refrigerators" in m for k, n, m in msgs)
    assert verify(_cats(), set())[0].kind == "no-text-layer"


def test_reconcile_prefers_verbatim_text():
    layout = _cats()
    layout[2] = Category(3, "Provision of Catering Servces", "HOSPITALITY")      # layout slip
    model = _cats()
    model[1] = Category(2, "Supply of Electronics and Home Appliances (TVs, Refrigerators)", "GENERAL")
    merged, issues = reconcile(layout, model, VOCAB)
    by = {c.number: c for c in merged}
    assert by[2].description == _cats()[1].description      # layout verbatim, model paraphrased
    assert by[3].description == "Provision of Catering Services"   # model verbatim, layout slipped
    assert len([i for i in issues if i.kind == "disagreement"]) == 2


def test_llm_extractor_sends_anonymised_text_not_the_pdf(tmp_path, monkeypatch):
    import tendersure.category_llm as cl
    monkeypatch.setattr(cl, "notice_text", lambda path: (
        "The Ethiopian Red Cross Society (ERCS) invites vendors. Contact clearskies@tendersure.africa "
        "or +251 955 210 999.\n1 Supply of Stationery and Toners"))
    payload = {"notice_title": "Notice", "client_name": "[CLIENT]", "closing_date": "September 10, 2026",
               "categories": [{"number": c.number, "description": c.description, "group": c.group,
                               "sub_categories": c.sub_categories, "kind": "goods"} for c in _cats()]}
    t = FakeTransport(payload)
    from tendersure.privacy import register_client
    register_client("ERCS", ["Ethiopian Red Cross Society", "Red Cross Society", "Ethiopian Red Cross"])
    data = LLMExtractor(llm=OpenRouterLLM(model="google/gemini-4-argon", transport=t)).ask("n.pdf", "ERCS")
    sent = json.dumps(t.calls[0][2])
    for secret in ("Red Cross", "ERCS", "clearskies", "tendersure", "955 210"):
        assert secret.lower() not in sent.lower()
    assert '"type": "file"' not in sent                      # never the PDF itself
    assert data["client_name"] == "ERCS"                    # placeholders restored locally


# --- category extraction helpers -----------------------------------------------

def test_sub_category_wrapping():
    lines = [(90, "Supply of office Stationery"), (106, "Supply of Toners and"), (121, "Cartridges"),
             (324, "Sugar, Milk Powder"), (339, "Fresh fruits, Vegetables, Tubers"), (352, "and Herbs")]
    assert _split_sub_categories(lines) == [
        "Supply of office Stationery", "Supply of Toners and Cartridges",
        "Sugar, Milk Powder", "Fresh fruits, Vegetables, Tubers and Herbs"]


@pytest.mark.parametrize("desc,kind", [
    ("Supply of Assorted Pharmaceuticals", "goods"),
    ("Supply, Installation and Maintenance of Generators", "goods+service"),
    ("Provision of Catering Services", "service"),
    ("Provision of Consultancy Services for Design of Buildings", "consultancy"),
    ("Provision of Civil Works in Building Construction", "works"),
    ("Supply of General Construction/Building Materials, wood works", "goods"),
])
def test_category_kind(desc, kind):
    assert category_kind(desc) == kind


def test_category_table_keeps_eligibility_gate_and_applies_to(tmp_path):
    from tendersure.categories import load, save
    cats = [Category(43, "Provision of Travel Agency Services (IATA Registered Only)", "SERVICES",
                     eligibility=["Trade License", "IATA Registration Certificate"],
                     applies_to=["Sole Proprietor", "Private Limited Company", "Share Company"]),
            Category(39, "Provision of Consultancy Services", "CONSULTANCY", gate_question=True,
                     applies_to=["Individual Consultant", "Private Limited Company"])]
    for name in ("cats.csv", "cats.json"):
        save(cats, str(tmp_path / name))
        assert load(str(tmp_path / name)) == cats

    old = tmp_path / "old.csv"            # a table written before these columns existed
    old.write_text("number,group,description,sub_categories,kind,client,version\n"
                   "1,GENERAL,Supply of Stationery,,goods,ERCS,v1\n")
    c = load(str(old))[0]
    assert (c.eligibility, c.gate_question, c.applies_to) == ([], False, [])


# --- real corpus (skipped without client data) ---------------------------------

def test_real_notice_sub_categories_are_all_read(real_corpus):
    import glob
    from tendersure.categories import extract_categories
    pdfs = glob.glob(f"{real_corpus}/ERCS*Invitation*.pdf")
    if not pdfs:
        pytest.skip("ERCS notice not present")
    cats = {c.number: c.sub_categories for c in extract_categories(pdfs[0], "ERCS")}
    # The notice's SUB-CATEGORY column, as printed (checked by hand, 2026-10-28).
    assert {n: subs for n, subs in cats.items() if subs} == {
        1: ["Supply of office Stationery", "Supply of Toners and Cartridges"],
        16: ["Laundry and Body Soaps", "Mattresses, Blankets, sleeping Matts and Bedsheets, Trapulin",
             "Jerry Can, Bucket, Washing Basin", "Sanitary pads and Dignity Kits", "Kitchen Sets"],
        34: ["Ground Coffee", "Tea", "Sugar, Milk Powder", "Fresh fruits, Vegetables, Tubers and Herbs",
             "Ethiopian Traditional Ingredients (Spices, Ghee Etc.)", "Dairy Products"],
        39: ["Motor Vehicle Tyres and Tubes", "Batteries", "Lubricants"],
        42: ["Feasibility Study and Assessment", "Market survey", "Business plan",
             "Monitoring and Evaluation on base line, Midterm, End term", "Gender and Social Inclusion"],
    }


# --- review loop ---------------------------------------------------------------


# --- trust: grading, conventions, standing rulings -----------------------------


def test_schema_trouble_is_retried_once_in_prompt_mode():
    replies = iter(['{"n": "one", "k": "a"}', '{"n": 1, "k": "a"}'])     # bent, then right

    def transport(url, headers, body):
        transport.bodies.append(body)
        return {"model": body["model"], "choices": [{"finish_reason": "stop",
                                                     "message": {"content": next(replies)}}]}
    transport.bodies = []
    llm = OpenRouterLLM(model="google/gemini-4-argon", transport=transport)
    assert llm.complete_json("s", "p", SCHEMA, "x") == {"n": 1, "k": "a"}
    assert "response_format" in transport.bodies[0] and "response_format" not in transport.bodies[1]
    assert llm.retried == 1


def test_auth_errors_are_not_retried():
    def transport(url, headers, body):
        transport.n += 1
        raise LLMError("OpenRouter HTTP 401: invalid key")
    transport.n = 0
    with pytest.raises(LLMError):
        OpenRouterLLM(model="m", transport=transport).complete_json("s", "p", SCHEMA, "x")
    assert transport.n == 1


def test_key_and_model_from_dotenv(tmp_path, monkeypatch):
    from tendersure.llm import load_dotenv
    env = tmp_path / ".env"
    env.write_text('# comment\nexport OPENROUTER_API_KEY="sk-or-test"\nTENDERSURE_MODEL=google/gemini-3.8-flash\n')
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("TENDERSURE_MODEL", "already/set")
    load_dotenv(str(env))
    import os
    assert os.environ["OPENROUTER_API_KEY"] == "sk-or-test"
    assert os.environ["TENDERSURE_MODEL"] == "already/set"        # existing variables win


# --- privacy -------------------------------------------------------------------

def test_anonymiser_round_trip_and_guard():
    from tendersure.privacy import Anonymiser, PrivacyError, register_clients
    register_clients(["ILRI"])                      # as loading the bank does for every client it holds
    a = Anonymiser("ERCS")
    raw = ("Is your company a current supplier of ERCS? Seen in ILRI-ET-078 for ILRI. "
           "Email procurement@redcross.org, call +251 911 234 567. Period 2026-2029, ISO/IEC 27001.")
    out = a.anonymise(raw)
    assert "ERCS" not in out and "ILRI" not in out and "redcross" not in out and "911 234" not in out
    assert "[CLIENT]" in out and "[CLIENT-" in out and "2026-2029" in out and "27001" in out
    assert a.leaks(out) == []
    assert a.restore(out).startswith("Is your company a current supplier of ERCS?")
    with pytest.raises(PrivacyError):
        a.guard(raw)


def test_raw_pdfs_are_refused():
    from tendersure.privacy import PrivacyError
    with pytest.raises(PrivacyError):
        OpenRouterLLM(model="m", transport=FakeTransport({})).complete_json("s", "p", SCHEMA, "x", pdf=b"%PDF")


def test_outbox_records_exactly_what_was_sent(tmp_path, monkeypatch):
    monkeypatch.setenv("TENDERSURE_OUTBOX", str(tmp_path / "outbox"))
    OpenRouterLLM(model="m", transport=FakeTransport({"n": 1, "k": "a"})).complete_json(
        "sys", "supplier of ERCS?", SCHEMA, "probe", client="ERCS")
    logged = (tmp_path / "outbox").glob("*probe*.txt").__next__().read_text()
    assert "supplier of [CLIENT]?" in logged and "ERCS" not in logged


def test_gemini_backend_requires_paid_tier_and_speaks_gemini():
    from tendersure.llm import GeminiLLM
    from tendersure.privacy import PrivacyError
    with pytest.raises(PrivacyError):
        GeminiLLM(model="gemini-4-argon", transport=lambda *a: {}, paid_tier=False)

    def transport(url, headers, body):
        transport.seen = (url, headers, body)
        return {"modelVersion": "gemini-4-argon-001",
                "candidates": [{"finishReason": "STOP", "content": {"parts": [
                    {"text": "thinking...", "thought": True}, {"text": '{"n": 1, "k": "b"}'}]}}]}
    llm = GeminiLLM(model="google/gemini-4-argon", transport=transport, paid_tier=True)
    assert llm.complete_json("sys", "p", SCHEMA, "x") == {"n": 1, "k": "b"}
    url, headers, body = transport.seen
    assert url.endswith("/models/gemini-4-argon:generateContent")
    assert body["generationConfig"]["responseJsonSchema"] == SCHEMA
    assert body["systemInstruction"]["parts"][0]["text"] == "sys"
    assert llm.last_model == "gemini-4-argon-001"


def test_make_llm_picks_the_backend(monkeypatch):
    from tendersure.llm import GeminiLLM, make_llm
    monkeypatch.setenv("TENDERSURE_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setenv("GEMINI_PAID_TIER", "yes")
    assert isinstance(make_llm(), GeminiLLM)


def test_notice_narrative_is_not_sent():
    from tendersure.category_llm import table_only
    text = ("The Ethiopian society, one of the 192 national Red Cross and Red Crescent societies around the world, "
            "was founded on July 8th, 1935, by government Decree.\n"
            "   #   CATEGORY DESCRIPTION        SUB-CATEGORY\n"
            "              GENERAL\n"
            "   1   Supply of Stationery and Toners   Supply of office Stationery\n"
            "Should you require any assistance, kindly contact us by phone, Telegram or WhatsApp at any time.\n"
            "   2   Supply of Electronics/ Home Appliances (TVs,\n")
    out = table_only(text)
    assert "1935" not in out and "Red Cross" not in out and "assistance" not in out
    assert "Supply of Stationery and Toners" in out and "Supply of Electronics" in out


# --- rewording ------------------------------------------------------------------


# --- the bank as the only source -------------------------------------------------

def test_bank_ingest_is_incremental_and_complete(corpus, tmp_path):
    from tendersure.store import BankStore, Source
    bank = BankStore(str(tmp_path / "bank.sqlite"))
    first = bank.ingest_folder(str(corpus), Source("past"))
    assert first["added"] == 2 and first["sheets_added"] == 4
    again = bank.ingest_folder(str(corpus), Source("past"))
    assert again["added"] == 0 and again["unchanged"] == 2          # nothing re-read
    fresh = {s.name: s for s in load_corpus(str(corpus), cache=False)}
    stored = {s.name: s for s in bank.load_sheets()}
    assert set(stored) == set(fresh)
    for name, s in stored.items():
        assert [r.criteria for r in s.rows] == [r.criteria for r in fresh[name].rows]
        assert [(x.label, x.marks) for x in s.structural] == [(x.label, x.marks) for x in fresh[name].structural]
    # a changed workbook replaces its earlier version
    wb = openpyxl.load_workbook(corpus / "BBB.xlsx")
    wb.active.cell(2, 2, "BBB-ET-001: Provision of Catering and Canteen Services")
    wb.save(corpus / "BBB.xlsx")
    changed = bank.ingest_folder(str(corpus), Source("past"))
    assert changed["replaced"] == 1 and bank.summary()["sheets"] == 4
    assert any(s.description.endswith("Canteen Services") for s in bank.load_sheets())


# --- AI reviewer: only what both passes agree on is applied -----------------------


def test_ai_runs_by_default_when_configured(monkeypatch):
    from tendersure.flows import Model
    monkeypatch.setenv("TENDERSURE_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_PAID_TIER", "yes")
    assert Model().wanted()[0]
    monkeypatch.setenv("GEMINI_PAID_TIER", "no")
    assert not Model().wanted()[0]                       # unpaid key: never used automatically
    monkeypatch.setenv("GEMINI_PAID_TIER", "yes")
    assert not Model(off=True).wanted()[0]


# --- glossary: short names and acronyms ------------------------------------------


@pytest.mark.parametrize("name,acronym", [
    ("TIN Certificate", "TIN"), ("Tax Compliance Certificate", "TCC"), ("SHE Policy", "SHE"),
    ("Structural Engineer CV", "SECV"), ("Accounts", "ACC"), ("Reference", "REF"),
    ("Bank account request details form", "BARDF"), ("Shareholder ID or passport", "SIDP"),
    ("Tax Compliance/Clearance Certificate", "TCC"), ("EPA License", "EPA")])
def test_acronyms_combine_the_short_names_letters(name, acronym):
    from tendersure.acronyms import acronym_for
    assert acronym_for(name) == acronym


@pytest.mark.parametrize("marks,scores,fixed", [
    (0, "1,2,3", "0,0,0"),          # NRC 'Lead time': 0 marks, options scored
    (3, "0,2", "0,3"),              # ILRI 'declared in default': best option short of the marks
    (2, "0,1,3", "0,1,2"),          # best option over the marks: scaled down
    (5, "0,5", None),               # already right
    (4, "0,0", None),               # no option is known to be best: left for a person
])
def test_best_option_is_scaled_to_the_rows_marks(marks, scores, fixed):
    from tendersure.parser import Row
    from tendersure.validate import fix_option_scores
    r = Row("", "", 0, criteria="q", answer_type=2, marks=marks, options="a,b,c"[:len(scores) * 2 - 1],
            option_scores=scores)
    note = fix_option_scores(r)
    assert r.option_scores == (fixed or scores) and bool(note) == bool(fixed)


# --- yes/no questions -------------------------------------------------------------


# --- learning from the bank ----------------------------------------------------------

def test_rewordings_group_and_confirmed_questions_stay_apart():
    from tendersure import grouping
    keys = ["does your company have the necessary technology and equipment to manage your operations efficiently",
            "does your organization have the necessary technology and equipment to manage your operations efficiently",
            "do you offer extended warranty on goods sold yes/no",
            "do you offer extended warranty on goods sold",
            "has the firm ever been declared in default of a contract"]
    g = grouping.group(keys)
    assert g[keys[1]] == keys[0] and g[keys[3]] == keys[2]
    assert len(set(g.values())) == 3
    confirmed = {keys[2], keys[3]}
    g = grouping.group(keys, apart=lambda a, b: a in confirmed and b in confirmed)
    assert g[keys[3]] == keys[3]                          # the team confirmed both: never merged
    cv = "attach evidencecv contract and education experience for {} with atleast 4 years experience"
    g = grouping.group([cv.format("structural engineer"), cv.format("architect"), cv.format("mep engineer"),
                        cv.format("electrical engineer"), cv.format("mechanical engineer")])
    assert len(set(g.values())) == 5                      # one template, five different documents


# --- category refinement -----------------------------------------------------------

def _draft_book(path, rows, header=("No", "Category Description")):
    """A draft list laid out like the clients': numbers in B, text in C, group rows."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["B3"], ws["C3"] = header
    for i, (num, text) in enumerate(rows, 4):
        ws.cell(i, 2, num)
        ws.cell(i, 3, text)
    wb.save(path)
    return str(path)


RC = [(None, "GENERAL"),
      (1, "Supply of office stationery"),
      (2, "Provision of Translation and Interpretation services"),
      (3, "Provision of travel agency services (IATA Registered Only)"),
      ("ICT", None),                                          # a group label in the number column
      (4, "Supply, installation and maintenance of ICT equipment (Servers, Routers)"),
      (5, "Supply and Maintenance of ICT Equipment (Computers, Laptops)"),
      (6, "Provision of repairs and maintenance of fire fighting eqiupment"),
      (7, "Provision of repairs and maintenance of fire fighting eqiupment")]


def test_draft_lists_are_read_in_both_client_layouts(tmp_path):
    from tendersure.drafts import read_draft
    rc = read_draft(_draft_book(tmp_path / "rc.xlsx", RC))
    assert [(d.id, d.group) for d in rc][:2] == [("1", "GENERAL"), ("2", "GENERAL")]
    assert [d.group for d in rc][3:] == ["ICT"] * 4
    nrc = read_draft(_draft_book(tmp_path / "nrc.xlsx", [
        ("NRC/2026-27/001", "Supply of ICT Equipment"), ("NRC/2026-27/023", "Supply of Stationery"),
        ("Category B", None), ("Reference", "Prequalification for Provision of Services"),
        ("NRC/2026 27/006", "Provision of household movers' services")],
        header=("Reference", "Prequalification for Supply of Goods")))
    assert [(d.id, d.group) for d in nrc] == [("1", "Prequalification for Supply of Goods"),
                                              ("23", "Prequalification for Supply of Goods"),
                                              ("6", "Prequalification for Provision of Services")]


def _requirements_book(path):
    """A draft with the optional columns (spec 07): sub-categories on rows
    under their category, licence / HR / technical cells, and an Individual
    Consultant note in a column with no header."""
    wb = openpyxl.Workbook()
    ws = wb.active
    for col, label in zip("BCDEFGH", ["Category #", "#", "Category Description", "SUB-CATEGORY",
                                     "Contractor Level", "HR", "Technical Specification"]):
        ws[f"{col}5"] = label
    rows = [{"D": "GENERAL"},
            {"C": 1, "D": "Supply of relief items", "E": "Soaps"}, {"E": "Blankets"}, {"E": "Buckets"},
            {"D": "CONSULTANCY"},
            {"C": 2, "D": "Provision of consultancy services", "E": "Data Collection",
             "I": "Includes Individual Consultant"},
            {"E": "Data Analysis"},
            {"C": 3, "D": "Provision of design consultancy for buildings", "E": "Consultancy certification ",
             "G": "Civil/ Hydraulic and related minimum 5 years, Economics"},
            {"D": "ENGINEERING WORKS and MATERIALS"},
            {"C": 4, "D": "Provision of minor construction works", "F": "min G5/ BC5 or above",
             "G": "Project Manager, Site engineer/Residential Engineer, Foreman",
             "H": "(Dump Truck, Excavator/back loader, pick up"},
            {"C": 5, "D": "Supply and installation of solar equipment",
             "H": "MAF/DAF, Evidence letter for min 1 year Warranty"}]
    for r, cells in enumerate(rows, 6):
        for col, v in cells.items():
            ws[f"{col}{r}"] = v
    wb.save(path)
    return str(path)


def test_a_draft_s_requirement_columns_are_read(tmp_path):
    from tendersure.drafts import read_draft
    d = {x.id: x for x in read_draft(_requirements_book(tmp_path / "req.xlsx"))}
    assert list(d) == ["1", "2", "3", "4", "5"]
    assert d["1"].sub_categories == ["Soaps", "Blankets", "Buckets"]
    assert (d["2"].sub_categories, d["2"].individual) == (["Data Collection", "Data Analysis"], True)
    assert not d["1"].individual
    assert d["3"].sub_categories == [] and d["3"].licence == ["Consultancy certification"]
    assert "sub-category column" in d["3"].notes[0]
    assert d["3"].hr == ["Civil/Hydraulic and related minimum 5 years", "Economics"]
    assert d["4"].licence == ["min G5/BC5 or above"]
    assert d["4"].hr == ["Project Manager", "Site engineer/Residential Engineer", "Foreman"]
    assert d["4"].technical == ["(Dump Truck, Excavator/back loader, pick up)"]
    assert d["5"].technical == ["MAF/DAF", "Evidence letter for min 1 year Warranty"]
    assert d["4"].group == "ENGINEERING WORKS and MATERIALS"        # small words may be lower case


@pytest.mark.parametrize("text,items", [
    ("Project Manager, Site engineer, 5 years", ["Project Manager", "Site engineer 5 years"]),
    ("A; B\nC", ["A", "B", "C"]),
    ("Mixer, (Pick up, Dump Truck), Pump", ["Mixer", "(Pick up, Dump Truck)", "Pump"]),
    ("", []),
])
def test_requirement_cells_split_into_items(text, items):
    from tendersure.drafts import split_items
    assert split_items(text) == items


@pytest.mark.parametrize("text,title", [
    ("Supply of office stationery and genuine toners & cartridges",
     "Supply of Office Stationery and Genuine Toners & Cartridges"),
    ("Provision of disposal services (e-waste, incineration etc.)",
     "Provision of Disposal Services (E-Waste, Incineration etc.)"),
    ("Supply of water, sanitation and hygiene (WASH) equipment", "Supply of Water, Sanitation and Hygiene (WASH) Equipment"),
])
def test_title_case_keeps_capitals_and_small_words(text, title):
    from tendersure.drafts import title_case
    assert title_case(text) == title


# --- gate question and applies to ---------------------------------------------------


# --- check after hand edits ------------------------------------------------------------


def test_incomplete_reference_blocks_and_missing_sections_are_found():
    from tendersure.check import check_standard_blocks
    from tendersure.parser import Row, Sheet
    s = Sheet("f", "S", "S", "S", "d", "AAA", 4, 21)
    ref = lambda n, q: Row("f", "S", 0, section="Trade Reference", sub_section=f"Ref {n}", criteria=q)
    s.rows = [Row("f", "S", 0, section="Declaration", criteria="I/We declare"),
              ref(1, "Client Name"), ref(1, "Contact person"), ref(1, "Attach evidence Project1"),
              ref(2, "Client Name"), ref(2, "Attach evidence Project 2")]
    got = [(f.rule, f.message) for f in check_standard_blocks(s)]
    assert ("STD-SECTION", "No Submission section.") in got
    assert any(rule == "STD-BLOCK" and "'Ref 2' lacks" in m and "contact person" in m for rule, m in got)
    assert len(got) == 2                                    # "Project1" / "Project 2" are the same question


def test_underscore_sheet_codes_and_names_inside_them_are_hidden():
    from tendersure.privacy import Anonymiser, PrivacyError, register_client
    register_client("NRC", ["Norwegian Refugee Council"])
    anon = Anonymiser("NRC")
    text = ("NEW CATEGORY: NRC_2027_28_030: Provision of Reception Services\n"
            "Draft copied from: NRC_2027_28_020: Provision of Freight Clearing\n"
            "Is your company a current supplier of Norwegian Refugee Council?")
    out = anon.anonymise(text)
    assert "NRC" not in out and "Norwegian" not in out and "[REF-" in out and "[CLIENT]" in out
    assert anon.leaks(out) == []
    with pytest.raises(PrivacyError):
        anon.guard("Built from NRC_2027_28_020")           # the final scan refuses a raw code
    assert "ERCS" not in Anonymiser("ERCS").anonymise("ERCS-ET-2026-002 and SNV-ET-2026_006")


# --- research: our data first, then the web ---------------------------------------------


def test_model_calls_run_side_by_side_and_report_in_one_thread():
    import threading
    import time
    from tendersure import parallel
    seen, threads = [], set()
    def slow(x):
        threads.add(threading.current_thread().name)
        time.sleep(0.05)
        if x == 3:
            raise ValueError("no answer")
        return x * 10
    main = threading.current_thread().name
    started = time.time()
    parallel.each(range(6), slow, lambda x, r, e: seen.append((x, r, type(e).__name__ if e else None,
                                                               threading.current_thread().name)), n=6)
    assert time.time() - started < 0.2                                              # not 6 x 0.05 s
    assert sorted((x, r, e) for x, r, e, _ in seen) == [(0, 0, None), (1, 10, None), (2, 20, None),
                                                         (3, None, "ValueError"), (4, 40, None), (5, 50, None)]
    assert {t for *_, t in seen} == {main} and len(threads) > 1


# --- the category's own requirements (spec 07 R4) -------------------------------------


# --- the client's brief (spec 07 B) -------------------------------------------------------

BRIEF = "Works contractors must own a dump truck; ask for site engineers with 5 years' experience."


def test_near_identical_tabs_with_spaces_and_brackets_in_their_names_are_graded(corpus):
    from copy import deepcopy
    from tendersure import trust
    sheets = load_corpus(str(corpus))[:1]
    a, b = deepcopy(sheets[0]), deepcopy(sheets[0])
    a.name, b.name, a.code, b.code, a.client, b.client = \
        "PSI General with Technical", "PSI Eng con (2)", None, None, None, None
    grades = trust.grade([a, b])                          # the other tab's name is read whole
    assert [g.tier for g in grades.values()].count(trust.SUPERSEDED) == 1
    assert any(r.startswith("earlier copy of PSI ") for g in grades.values() for r in g.reasons)


# --- the client's benchmark (spec 08) ----------------------------------------------------


def test_a_prefix_without_a_separator_still_gives_clean_codes():
    assert Category(46, "x").code("PSI-ET-2026") == "PSI-ET-2026-046"
    assert Category(46, "x").code("PSI-ET-2026-") == "PSI-ET-2026-046"
    assert Category(46, "x").code("NRC_2027_28_") == "NRC_2027_28_046"


@pytest.mark.parametrize("flags,system,compliance,want", [
    ((True, True), None, 5.0, (False, True)),      # both, compliance marks: M
    ((True, True), 5.0, None, (True, False)),      # both, system marks: L
    ((False, True), 5.0, None, (True, False)),     # M but the marks are System marks: L
    ((False, True), None, 0.0, (False, True)),     # a 0-mark compliance upload: left alone
])
def test_where_an_upload_s_marks_sit_decides_its_flag(flags, system, compliance, want):
    from tendersure.parser import Row
    from tendersure.validate import fix_upload_flags
    r = Row("", "", 0, criteria="Attach x", answer_type=5, marks=(system or compliance or 0.0), system=system,
            compliance=compliance, attachment=flags[0], compliance_attach=flags[1])
    fix_upload_flags(r)
    assert (r.attachment, r.compliance_attach) == want and (r.system, r.compliance) == (system, compliance)


def test_options_on_a_question_that_takes_none_are_cleared():
    from tendersure.parser import Row
    from tendersure.validate import fix_stray_options
    r = Row("", "", 0, criteria="Company name", answer_type=1, marks=0.0, options="A, B", option_scores="0,0")
    assert fix_stray_options(r) and (r.options, r.option_scores) == (None, None)
    s = Row("", "", 0, criteria="Pick one", answer_type=2, marks=0.0, options="A, B", option_scores="0,0")
    assert fix_stray_options(s) is None and s.options == "A, B"


def test_an_eligibility_upload_stays_compliance_flagged():
    from tendersure.parser import Row
    from tendersure.validate import fix_upload_flags
    r = Row("", "", 0, criteria="Please attach a valid Trade license", answer_type=5, marks=2.0, system=2.0,
            attachment=True, compliance_attach=True, eligibility=True)
    fix_upload_flags(r)
    assert (r.attachment, r.compliance_attach) == (False, True)


@pytest.mark.parametrize("system,compliance,at,want", [
    (0.0, 5.0, 5, (None, 5.0)), (5.0, 0.0, 1, (5.0, None)), (0.0, 0.0, 5, (None, 0.0)), (0.0, 0.0, 1, (0.0, None)),
])
def test_marks_sit_in_one_column(system, compliance, at, want):
    from tendersure.parser import Row
    from tendersure.validate import fix_marks_columns
    r = Row("", "", 0, criteria="x", answer_type=at, marks=system + compliance, system=system, compliance=compliance)
    fix_marks_columns(r)
    assert (r.system, r.compliance) == want


def test_the_model_s_own_sub_category_question_is_the_standard_one():
    from tendersure.validate import SUB_CATEGORY
    assert SUB_CATEGORY.search("Select the product sub-categories your company is able to supply")
    assert SUB_CATEGORY.search("Please select the subcategory you would like to participate in")
    assert not SUB_CATEGORY.search("Attach a letter that specifies your experience for the given category/sub-category")


# --- client rules (spec 12 C) -----------------------------------------------------------------


# --- PSI's Version 2 comments (spec 14) -------------------------------------------------------


def test_long_questions_get_rows_high_enough_to_show_them():
    """Spec 14 D: wrap text shows only as many lines as the row is high."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment
    from tendersure.writer import _fit_height
    ws = Workbook().active
    ws.column_dimensions["D"].width = 58
    for r, text in ((1, "x " * 150), (2, "Company name")):
        c = ws.cell(r, 4, text.strip())
        c.alignment = Alignment(wrap_text=True)
        _fit_height(ws, r, 4, 4)
    assert ws.row_dimensions[1].height >= 5 * 14 and ws.row_dimensions[2].height is None


# --- the client's rules as checks (spec 15) ---------------------------------------------------


# --- what PSI taught us (spec 16) -------------------------------------------------------------


# --- PSI's Version 3 comments (spec 17) -------------------------------------------------------


