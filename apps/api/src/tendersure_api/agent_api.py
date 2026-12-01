"""/api/exercises/<id>/agent: the job's conversation with the agent (spec 22 D). The team starts the draft
from its meeting draft (each group of categories taking the tab the team confirms) with a prompt saying
what it wants, or from past work; then writes messages the agent works through (the bank first, the web
when past work has no answer), undoes a reply, looks at a sheet, and writes the workbook. Starting,
messages and the workbook run as jobs."""

import os
import time
from typing import Dict, List, Literal, Optional

from flask import abort, current_app
from flask_openapi3 import APIBlueprint, Tag
from pydantic import BaseModel, Field

from tendersure import flows

from .exercises import ExercisePath
from .jobs_api import Job
from .workspaces import NotFound

bp = APIBlueprint("agent", __name__, url_prefix="/api/exercises/<exercise_id>/agent", abp_tags=[Tag(name="agent")])
BUILDS = "builds"


class ChangeOut(BaseModel):
    sheet: str
    what: str = Field(description="removed, reworded, added, set, moved, fixed, named, marks, source")
    question: str
    detail: str
    because: str = Field(description="the message it answered, or 'body'")
    why: str = ""


class StepOut(BaseModel):
    tool: str
    args: str
    result: str


class MessageOut(BaseModel):
    id: str
    at: str
    role: Literal["team", "agent", "system"]
    text: str
    author: str = ""
    version: int
    changes: List[ChangeOut] = []
    steps: List[StepOut] = []
    notes: List[str] = []
    error: bool = False
    answers: Optional[str] = Field(None, description="the team message this one answers (a reply, or a note that "
                                                     "it could not be answered)")


class SheetSummary(BaseModel):
    code: str
    number: int
    description: str
    group: Optional[str] = None
    source: str = Field(description="the past sheet it was copied from, and why")
    questions: int
    total: float
    findings: int


class AgentState(BaseModel):
    started: bool
    client: Optional[str] = None
    draft: Optional[str] = Field(None, description="the meeting draft the first version came from")
    version: int
    versions: List[int]
    messages: List[MessageOut]
    sheets: List[SheetSummary]


class RowOut(BaseModel):
    kind: Literal["question", "subtotal", "total"]
    section_key: Optional[str] = None
    changed: bool = False
    section: Optional[str] = None
    sub_section: Optional[str] = None
    criteria: Optional[str] = None
    marks: Optional[float] = None
    system: Optional[float] = None
    compliance: Optional[float] = None
    eligibility: Optional[bool] = None
    archive_short_name: Optional[str] = None
    acronym: Optional[str] = None
    answer_type: Optional[int] = None
    mandatory: Optional[bool] = None
    attachment: Optional[bool] = None
    compliance_attach: Optional[bool] = None
    options: Optional[str] = None
    option_scores: Optional[str] = None
    gate_question: Optional[bool] = None
    applies_to: Optional[str] = None
    verify_against: Optional[str] = None


class SheetOut(BaseModel):
    code: str
    description: str
    group: Optional[str] = None
    source: str
    total: float
    rows: List[RowOut]


class StartIn(BaseModel):
    round: Optional[str] = Field(None, description="the round whose approved category list is drafted; none: the latest")
    list_id: Optional[int] = Field(None, description="draft this category list from the bank instead")
    draft: Optional[str] = Field(None, description="the meeting draft, a file of the exercise (uploads/...); "
                                                   "none: start from past work in the bank")
    tabs: Dict[str, str] = Field({}, description="group -> the draft's tab for it; groups left out take the proposed tab")
    message: str = Field("", description="what the team wants from the draft: the agent works on it right away")
    author: str = ""


class DraftTabsIn(BaseModel):
    draft: str = Field(description="the meeting draft, a file of the exercise (uploads/...)")
    round: Optional[str] = None
    list_id: Optional[int] = None


class TabChoiceOut(BaseModel):
    group: str
    categories: List[int]
    tab: str = Field(description="the tab proposed for the group")
    sure: bool = Field(description="false: another tab is as close; the team should check")
    why: str
    others: List[str]


class DraftTabs(BaseModel):
    draft: str
    list: int = Field(description="the category list the groups come from")
    tabs: List[str]
    groups: List[TabChoiceOut]


class MessageIn(BaseModel):
    text: str
    author: str = Field("", description="who is writing (the app has one team login)")


class SheetPath(BaseModel):
    exercise_id: str
    code: str


def _exercise(eid: str):
    store = current_app.config["WORKSPACES"]
    try:
        return store, store.get(eid)
    except NotFound as e:
        abort(404, description=str(e))


def _draft_file(store, eid: str, rel: Optional[str]) -> Optional[str]:
    """A file of the exercise, checked to be one (and an .xlsx workbook)."""
    if not rel:
        return None
    try:
        store.resolve(eid, rel)
    except NotFound as e:
        abort(404, description=str(e))
    if not rel.lower().endswith(".xlsx"):
        abort(400, description="the meeting draft is an .xlsx workbook")
    return rel


def _state(folder: str) -> dict:
    return AgentState(**flows.agent_state(folder)).model_dump()


@bp.get("", responses={200: AgentState})
def state(path: ExercisePath):
    store, _ = _exercise(path.exercise_id)
    return _state(store.folder(path.exercise_id))


@bp.post("/draft-tabs", responses={200: DraftTabs})
def draft_tabs(path: ExercisePath, body: DraftTabsIn):
    """The meeting draft's tabs, and the tab proposed for each group of the category list (sure, or to be
    checked by the team) before the draft starts."""
    store, ex = _exercise(path.exercise_id)
    rel = _draft_file(store, ex.id, body.draft)
    return DraftTabs(**flows.agent_draft_tabs(store.folder(ex.id), ex.client, rel, body.round, body.list_id)).model_dump()


@bp.post("/start", responses={202: Job})
def start(path: ExercisePath, body: StartIn):
    """Start (or start again) the draft: from the meeting draft, each group taking its tab, or from past
    work; then the agent works on the team's message. Starting again keeps the conversation and adds a
    version."""
    store, ex = _exercise(path.exercise_id)
    folder = store.folder(ex.id)
    rel = _draft_file(store, ex.id, body.draft)
    brief = store.brief(ex.id)

    def step():
        flows.agent_start(folder, ex.client, ex.prefix or None, ex.id, body.round, body.list_id, ex.client_name,
                          draft=rel, tabs=body.tabs, message=body.message, author=body.author.strip(), brief=brief)
        return {"started": True}
    job = current_app.config["JOBS"].submit("agent-start", f"Start {ex.client}'s draft", step, exercise_id=ex.id)
    return Job.of(job).model_dump(), 202


@bp.post("/message", responses={202: Job})
def message(path: ExercisePath, body: MessageIn):
    """A message for the agent, as a job: its lines are the agent's steps; its result the reply."""
    store, ex = _exercise(path.exercise_id)
    if not body.text.strip():
        abort(400, description="write a message first")
    folder, brief = store.folder(ex.id), store.brief(ex.id)

    def step():
        return flows.agent_message(folder, body.text, body.author.strip(), brief=brief)
    job = current_app.config["JOBS"].submit("agent", body.text[:60], step, exercise_id=ex.id)
    return Job.of(job).model_dump(), 202


@bp.post("/undo", responses={200: AgentState})
def undo(path: ExercisePath):
    """Back to the version before the last reply."""
    store, ex = _exercise(path.exercise_id)
    flows.agent_undo(store.folder(ex.id))
    return _state(store.folder(ex.id))


@bp.get("/sheets/<code>", responses={200: SheetOut})
def sheet(path: SheetPath):
    store, ex = _exercise(path.exercise_id)
    try:
        return SheetOut(**flows.agent_sheet(store.folder(ex.id), path.code)).model_dump()
    except flows.FlowError as e:
        abort(404, description=str(e))


@bp.post("/export", responses={202: Job})
def export(path: ExercisePath):
    """The current version as the upload workbook, checked; it lands in the exercise's builds/ folder."""
    store, ex = _exercise(path.exercise_id)
    folder = store.folder(ex.id)
    rel = os.path.join(BUILDS, f"{ex.client}_{time.strftime('%Y%m%d-%H%M%S')}.xlsx")

    def step():
        out = flows.agent_export(folder, os.path.join(folder, rel))
        return {**out, "workbook": rel}
    job = current_app.config["JOBS"].submit("agent-export", f"Write {ex.client}'s workbook", step, exercise_id=ex.id)
    return Job.of(job).model_dump(), 202
