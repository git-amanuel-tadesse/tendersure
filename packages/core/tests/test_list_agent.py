"""Step 1, the category list as a conversation (spec 22 D): the client's draft as written, the team's
messages worked through with the list tools (past approved lists first), undo, and approval into the bank,
which step 2 (the criteria) then starts from. A scripted model stands in for the AI. Synthetic clients."""

import json

import openpyxl
import pytest

from tendersure import flows
from tendersure.brain.agent import MAX_STEPS
from tendersure.brain.list_agent import itemize
from tendersure.store import BankStore, Source


class Script:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def complete_json(self, system, prompt, schema, name, client=None):
        self.prompts.append(prompt)
        return self.answers.pop(0)


def step(tool, **args):
    return {"tool": tool, "args": json.dumps(args), "reply": ""}


def reply(text):
    return {"tool": "", "args": "{}", "reply": text}


DRAFT = [  # as step 1 reads a client's draft: its own numbers, groups and sub-categories
    {"id": "1", "description": "supply of stationery and toners", "group": "GENERAL", "sub_categories": []},
    {"id": "2", "description": "Supply of Office Furniture", "group": "GENERAL", "sub_categories": []},
    {"id": "4", "description": "4 Provision of Catering services", "group": "HOTEL", "sub_categories": ["Lunch", "Lunch"]},
    {"id": "5", "description": "Provision of catering services", "group": "HOTEL", "sub_categories": []},
    {"id": "r9", "description": "Supply of Laptops and Printers", "group": None, "sub_categories": []},
]


@pytest.fixture
def lists(corpus, tmp_path):
    bank = str(tmp_path / "bank.sqlite")
    flows.ingest(str(corpus), bank, str(tmp_path / "reports"), Source("approved"))
    wb = openpyxl.Workbook()
    for row in (["#", "Category Description", "Sub-Category"], ["GENERAL", None, None],
                [1, "Supply of Office Stationery and Toners", None], [2, "Supply of Office Furniture and Fittings", None],
                ["ICT", None, None], [3, "Supply of Laptops, Desktops and Printers", "Laptops"]):
        wb.active.append(row)
    wb.save(tmp_path / "past.xlsx")
    past = flows.add_list(str(tmp_path / "past.xlsx"), Source("approved", "2025", client="AAA"), bank=bank)
    folder = str(tmp_path / "exercise")
    flows.list_start(folder, "CCC", "ccc-2027", "uploads/CCC draft.xlsx", ["Goods"], DRAFT, bank=bank)
    return folder, bank, past["id"]


def _items(folder):
    return [(d["id"], d["group"], d["description"]) for d in flows.list_state(folder)["items"]]


def test_the_first_version_is_the_clients_draft_as_written(lists):
    folder, bank, _ = lists
    st = flows.list_state(folder)
    assert st["started"] and st["version"] == 1 and st["file"] == "uploads/CCC draft.xlsx" and st["tabs"] == ["Goods"]
    assert [d["id"] for d in st["items"]] == ["1", "2", "4", "5", "r9"]                 # its own numbers
    assert st["messages"][0]["text"].startswith("List started from the client's draft CCC draft.xlsx (Goods): "
                                                "5 categories in 2 groups, as written.")


def test_past_lists_lead_and_every_change_is_kept_with_its_reason(lists):
    folder, bank, past = lists
    model = Script(
        step("lists"),
        step("check"),
        step("edit", action="merge", categories=["4", "5"], text="Provision of Catering Services",
             why="4 and 5 are the same category"),
        step("take_wording", source="AAA", min_alike=0.4, groups=True, sub_categories=True,
             why="the team uses AAA's approved wording"),
        step("edit", action="title_case", categories="all"),
        reply("Merged the two catering lines and took AAA's wording and groups where they match."))
    out = flows.list_message(folder, "Remove repetition and use AAA's approved wording", author="sara", bank=bank,
                             llm=model)
    assert out["version"] == 2
    seen = flows.list_state(folder)["messages"][-1]["steps"]
    assert seen[0]["result"].startswith(f"list {past}: AAA approved round 2025, 3 categories")    # no CCC list yet
    assert "4 and 5 are 100% alike" in seen[1]["result"] and "4 starts with a number" in seen[1]["result"]
    assert "4 repeats a sub-category" in seen[1]["result"]
    assert _items(folder) == [
        ("1", "GENERAL", "Supply of Office Stationery and Toners"),
        ("2", "GENERAL", "Supply of Office Furniture and Fittings"),
        ("3", "HOTEL", "Provision of Catering Services"),
        ("4", "ICT", "Supply of Laptops, Desktops and Printers"),
    ]                                                                     # numbered again, groups together
    items = flows.list_state(folder)["items"]
    assert items[2]["sub_categories"] == ["Lunch"] and items[3]["sub_categories"] == ["Laptops"]
    assert all(d["changed"] for d in items)
    changes = flows.list_state(folder)["messages"][-1]["changes"]
    assert {c["what"] for c in changes} >= {"merged", "reworded", "moved", "sub-categories"}
    assert next(c for c in changes if c["what"] == "merged")["why"] == "4 and 5 are the same category"


def test_lists_put_this_clients_own_first_and_drafts_last(lists, tmp_path):
    folder, bank, past = lists
    wb = openpyxl.Workbook()
    for row in (["#", "Category Description"], [1, "Supply of Paper"]):
        wb.active.append(row)
    wb.save(tmp_path / "ddd.xlsx")
    d = flows.add_list(str(tmp_path / "ddd.xlsx"), Source("draft", client="DDD"), bank=bank)["id"]
    wb.active.append([2, "Supply of Ink"])                 # other content: not the same file as DDD's
    wb.save(tmp_path / "ccc.xlsx")
    own = flows.add_list(str(tmp_path / "ccc.xlsx"), Source("past", "2025", client="CCC"), bank=bank)["id"]
    model = Script(step("lists"), step("past"), reply("Seen."))
    flows.list_message(folder, "Which lists are there?", bank=bank, llm=model)
    seen = flows.list_state(folder)["messages"][-1]["steps"]
    lines = seen[0]["result"].splitlines()
    assert [ln.split(":")[0] for ln in lines] == [f"list {own}", f"list {past}", f"list {d}"]
    assert "CCC (this client) past" in lines[0]
    assert seen[1]["result"].startswith("error: past needs the words")


def test_taking_wording_ignores_a_difference_in_capitals_alone(lists):
    folder, bank, _ = lists
    flows.list_message(folder, "Shape", bank=bank, llm=Script(
        step("edit", action="reword", categories=["2"], text="Supply Of Office Furniture And Fittings"),
        step("take_wording", source="AAA", min_alike=0.4), reply("Done.")))
    assert flows.list_state(folder)["items"][1]["description"] == "Supply Of Office Furniture And Fittings"


def test_taking_sub_categories_never_shortens_ours(lists):
    folder, bank, past = lists
    model = Script(step("edit", action="sub_categories", categories=["r9"], sub_categories=["Laptops", "Printers"]),
                   step("take_wording", source="AAA", min_alike=0.3, sub_categories=True), reply("Done."))
    flows.list_message(folder, "Take AAA's wording and sub-categories", bank=bank, llm=model)
    laptops = next(d for d in flows.list_state(folder)["items"] if "Laptops" in d["description"])
    assert laptops["sub_categories"] == ["Laptops", "Printers"]          # AAA has only "Laptops": ours stay
    assert "kept its 2 sub-categories (list" in flows.list_state(folder)["messages"][-1]["steps"][1]["result"]


def test_the_list_edits(lists):
    folder, bank, _ = lists
    flows.list_message(folder, "Shape it", bank=bank, llm=Script(
        step("edit", action="split", categories=["1"], into=["Supply of Stationery", "Supply of Toners"]),
        step("edit", action="add", text="Supply of Kitchen Equipment", group="HOTEL", after="4"),
        step("edit", action="move", categories=["r9"], group="ICT"),
        step("edit", action="rename_group", group="HOTEL", text="HOSPITALITY"),
        step("edit", action="order_groups", groups=["ICT", "GENERAL", "HOSPITALITY"]),
        step("edit", action="sub_categories", categories=["2"], add=["Chairs", "Desks"]),
        step("edit", action="individual", categories=["5"], value=True),
        step("edit", action="remove", categories=["4"]),
        reply("Done.")))
    st = flows.list_state(folder)
    assert [(d["id"], d["group"], d["description"]) for d in st["items"]] == [
        ("1", "ICT", "Supply of Laptops and Printers"),
        ("2", "GENERAL", "Supply of Stationery"),
        ("3", "GENERAL", "Supply of Toners"),
        ("4", "GENERAL", "Supply of Office Furniture"),
        ("5", "HOSPITALITY", "Supply of Kitchen Equipment"),
        ("6", "HOSPITALITY", "Provision of catering services"),
    ]
    assert st["items"][3]["sub_categories"] == ["Chairs", "Desks"] and st["items"][5]["individual"]


@pytest.mark.parametrize("title, up_to, cut", [
    ("Supply of Garden Equipment (Hoses, Rakes, Wheel Barrows, etc.)", "",
     ("Supply of Garden Equipment", ["Hoses", "Rakes", "Wheel Barrows"])),
    ("Supply of Sound Equipment including Speakers, Mixers,Cables, Stage Lights (Lamps, Stands, etc.), and Related Items",
     "Equipment", ("Supply of Sound Equipment",
                   ["Speakers", "Mixers", "Cables", "Stage Lights (Lamps, Stands)", "Related Items"])),
    ("Supply of Farm Tools and Equipments(Hoes, Seed Trays, Sprayers etc. )", "Equipment",
     ("Supply of Farm Tools and Equipments", ["Hoes", "Seed Trays", "Sprayers"])),
    ("Provision of Printed Items (Non-Paper Based) (e.g., Mugs, Pens, etc.)", "",
     ("Provision of Printed Items (Non-Paper Based)", ["Mugs", "Pens"])),
    ("Supply of Building Materials, i.e. Cement, Sand, and Paint, Pipes(eg. Elbows, Valves, etc...) and Hardware", "",
     ("Supply of Building Materials", ["Cement", "Sand", "Paint", "Pipes (Elbows, Valves)", "Hardware"])),
    ("Provision of Hall Hire (Venue, including Chairs, Sound, etc.)", "Equipment",
     ("Provision of Hall Hire", ["Venue", "Chairs", "Sound"])),        # the word only in brackets: the brackets
])
def test_a_title_that_lists_its_items_is_cut_into_title_and_items(title, up_to, cut):
    assert itemize(title, up_to)[:2] == cut


def test_a_title_that_lists_nothing_is_left_as_it_is():
    assert itemize("Provision of Cleaning Services") == ("Provision of Cleaning Services", [], "no items are listed in it")


def test_itemize_does_many_categories_in_one_step_and_keeps_their_sub_categories(lists):
    folder, bank, _ = lists
    model = Script(step("edit", action="reword", categories=["2"], text="Supply of Office Furniture (Chairs, Desks, etc.)"),
                   step("edit", action="sub_categories", categories=["2"], sub_categories=["Desks", "Shelves"]),
                   step("edit", action="itemize", categories=["2", "5", "r9"], why="items as sub-categories"),
                   reply("Done."))
    flows.list_message(folder, "Make the listed items sub-categories", bank=bank, llm=model)
    furniture = next(d for d in flows.list_state(folder)["items"] if "Furniture" in d["description"])
    assert (furniture["description"], furniture["sub_categories"]) == ("Supply of Office Furniture",
                                                                      ["Desks", "Shelves", "Chairs"])
    result = flows.list_state(folder)["messages"][-1]["steps"][2]["result"]
    assert {'2: removed "(Chairs, Desks, etc.)"', "2: sub-categories: added 'Chairs'", "2: items in its last brackets",
            "5: unchanged, no items are listed in it"} <= set(result.splitlines())


def test_many_categories_are_reworded_in_one_step_and_check_names_slips(lists):
    folder, bank, _ = lists
    model = Script(step("edit", action="reword", texts={"1": "Supply of Stationery(Pens, Paper etc )", "5": "Catering ."}),
                   step("check"),
                   step("edit", action="reword", texts={"1": "Supply of Stationery (Pens, Paper, etc.)", "5": ""}),
                   step("edit", action="reword", texts=["1"]),
                   reply("Done."))
    flows.list_message(folder, "Tidy the wording", bank=bank, llm=model)
    steps = flows.list_state(folder)["messages"][-1]["steps"]
    assert steps[0]["result"].splitlines() == [                           # the numbers within the turn
        "2 changes to categories 1, 5", '1: "supply" -> "Supply"; "stationery and toners" -> "Stationery(Pens, Paper etc )"',
        '5: "Provision of catering services" -> "Catering ."']
    assert {"no space before a bracket: 1", "a space inside a bracket: 1", '"etc" without its full stop: 1',
            "ends with a full stop: 5"} <= set(steps[1]["result"].splitlines())
    assert "reword needs the new wording" in steps[2]["result"] and "texts is an object" in steps[3]["result"]
    items = [d["description"] for d in flows.list_state(folder)["items"]]
    assert (items[0], items[3]) == ("Supply of Stationery(Pens, Paper etc )", "Catering .")


def test_past_finds_a_few_words_in_a_long_wording(lists):
    folder, bank, past = lists
    model = Script(step("past", text="Desktops"), reply("Seen."))
    flows.list_message(folder, "How was it worded?", bank=bank, llm=model)
    assert flows.list_state(folder)["messages"][-1]["steps"][0]["result"].startswith(
        f'"Supply of Laptops, Desktops and Printers" [ICT] in list {past}')


def test_out_of_steps_the_agent_still_says_what_it_did_and_what_is_left(lists):
    folder, bank, _ = lists
    model = Script(*[step("overview")] * MAX_STEPS, reply("Looked at the list; 2 and 5 are left."))
    out = flows.list_message(folder, "Do everything", bank=bank, llm=model)
    assert out["reply"].startswith("Looked at the list; 2 and 5 are left.") and "step limit" in out["reply"]
    assert "YOU HAVE NO STEPS LEFT" in model.prompts[-1]


def test_mistakes_go_back_to_the_model_and_undo_steps_back(lists):
    folder, bank, _ = lists
    model = Script(step("edit", action="reword", categories=["99"], text="x"), step("edit", action="paint"),
                   step("take_wording", source="ZZZ"), reply("I could not find those."))
    out = flows.list_message(folder, "Fix 99", bank=bank, llm=model)
    assert out["version"] == 1 and out["changes"] == 0
    assert "no category 99" in model.prompts[1] and "no action 'paint'" in model.prompts[2]
    assert "no list 'ZZZ'" in model.prompts[3]
    flows.list_message(folder, "Remove 2", bank=bank, llm=Script(step("edit", action="remove", categories=["2"]),
                                                                 reply("Removed.")))
    assert len(flows.list_state(folder)["items"]) == 4
    assert [d["changed"] for d in flows.list_version(folder, 2)["items"]] == [False] * 4      # a removal marks none
    assert len(flows.list_version(folder, 1)["items"]) == 5
    with pytest.raises(flows.FlowError, match="no version 9"):
        flows.list_version(folder, 9)
    st = flows.list_undo(folder)
    assert st["version"] == 1 and len(st["items"]) == 5
    with pytest.raises(flows.FlowError, match="nothing to undo"):
        flows.list_undo(folder)
    # a version made after an undo goes back to the one it was made from, not to the number before it
    flows.list_message(folder, "Remove 3", bank=bank, llm=Script(step("edit", action="remove", categories=["4"]),
                                                                 reply("Removed.")))
    assert flows.list_state(folder)["version"] == 3
    assert flows.list_undo(folder)["version"] == 1


def test_the_approved_list_goes_to_the_bank_and_the_criteria_start_from_it(lists, tmp_path):
    folder, bank, _ = lists
    flows.list_message(folder, "Tidy", bank=bank, llm=Script(
        step("edit", action="merge", categories=["4", "5"], text="Provision of Catering Services"),
        step("edit", action="move", categories=["r9"], group="ICT"), reply("Tidied.")))
    with pytest.raises(flows.FlowError, match="which round"):
        flows.list_approve(folder, "", str(tmp_path / "x.xlsx"), bank)
    out = flows.list_approve(folder, "2027", str(tmp_path / "CCC categories.xlsx"), bank)
    assert out["categories"] == 4 and out["version"] == 2
    ccc = next(c for c in BankStore(bank).contents() if c["code"] == "CCC")
    assert [(l["standing"], l["round"], l["categories"]) for l in ccc["lists"]] == [("approved", "2027", 4)]
    st = flows.list_state(folder)
    assert st["approved"]["list"] == out["list"] and st["messages"][-1]["text"].startswith("Approved: version 2")
    rows = [r for r in openpyxl.load_workbook(out["workbook"]).active.iter_rows(values_only=True)]
    assert ("#", "Category Description", "Sub-Category") in rows and (4, "Supply of Laptops and Printers", None) in rows
    # step 2 drafts the criteria for exactly this list
    crit = flows.agent_start(str(tmp_path / "exercise"), "CCC", "CCC-ET-2027-", "ccc-2027", round="2027", bank=bank)
    assert [s["description"] for s in crit["sheets"]] == ["supply of stationery and toners", "Supply of Office Furniture",
                                                         "Provision of Catering Services", "Supply of Laptops and Printers"]


def test_the_list_needs_a_draft_and_a_started_conversation(tmp_path):
    with pytest.raises(flows.FlowError, match="read the client's draft first"):
        flows.list_start(str(tmp_path), "CCC", "x", "uploads/x.xlsx", [], [], bank=str(tmp_path / "b.sqlite"))
    with pytest.raises(flows.FlowError, match="start the list first"):
        flows.list_message(str(tmp_path), "hi", llm=Script())
