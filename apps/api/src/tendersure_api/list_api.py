"""/api/exercises/<id>/list: step 1, the category list as a conversation (spec 22 D). It starts from the
client's draft as read on this page (refine/draft.json) and the team's message; the agent works on it
(past approved lists first, the web when they have no answer); undo steps back one reply; approving stores
the current version in the bank as the client's approved list, which the criteria (step 2) start from."""

import os
import time
from typing import List, Optional

from flask import abort, current_app
from flask_openapi3 import APIBlueprint, Tag
from pydantic import BaseModel, Field

from tendersure import flows

from .agent_api import MessageOut
from .exercises import ExercisePath
from .jobs_api import Job
from .refine_api import _draft_state
from .workspaces import NotFound

bp = APIBlueprint("list", __name__, url_prefix="/api/exercises/<exercise_id>/list", abp_tags=[Tag(name="list")])
BUILDS = "builds"


class ListItemOut(BaseModel):
    id: str = Field(description="its number in this version")
    description: str
    group: Optional[str] = None
    sub_categories: List[str] = []
    individual: bool = False
    codes: List[str] = []
    changed: bool = Field(False, description="the last reply changed it")


class Approved(BaseModel):
    version: int
    list: int = Field(description="the approved list's id in the bank")
    round: str
    file: str


class ListState(BaseModel):
    started: bool
    client: Optional[str] = None
    file: Optional[str] = Field(None, description="the client's draft it started from")
    tabs: List[str] = []
    version: int
    versions: List[int]
    messages: List[MessageOut]
    items: List[ListItemOut]
    approved: Optional[Approved] = None


class ListVersion(BaseModel):
    version: int
    items: List[ListItemOut]


class VersionPath(BaseModel):
    exercise_id: str
    version: int


class ListStartIn(BaseModel):
    message: str = Field("", description="what the team wants from the client's draft: worked on right away")
    author: str = ""


class ListMessageIn(BaseModel):
    text: str
    author: str = ""


class ApproveIn(BaseModel):
    round: str = Field(description="the round the list is for, e.g. 2027-2028")


class ApproveOut(BaseModel):
    list: int
    version: int
    categories: int
    workbook: str = Field(description="the list as written, in the exercise's files")


def _exercise(eid: str):
    store = current_app.config["WORKSPACES"]
    try:
        return store, store.get(eid)
    except NotFound as e:
        abort(404, description=str(e))


def _state(folder: str) -> dict:
    st = flows.list_state(folder)
    if st.get("approved"):
        st["approved"] = {**st["approved"], "file": os.path.relpath(st["approved"]["file"], folder)}
    return ListState(**st).model_dump()


@bp.get("", responses={200: ListState})
def state(path: ExercisePath):
    store, ex = _exercise(path.exercise_id)
    return _state(store.folder(ex.id))


@bp.get("/versions/<int:version>", responses={200: ListVersion})
def version(path: VersionPath):
    """One version of the list as it stood; `changed` marks what the reply that made it changed."""
    store, ex = _exercise(path.exercise_id)
    try:
        return ListVersion(**flows.list_version(store.folder(ex.id), path.version)).model_dump()
    except flows.FlowError as e:
        abort(404, description=str(e))


@bp.post("/start", responses={202: Job})
def start(path: ExercisePath, body: ListStartIn):
    """Start (or start again) the list from the client's draft as read on this page, then work on the
    team's message."""
    store, ex = _exercise(path.exercise_id)
    folder = store.folder(ex.id)
    draft = _draft_state(folder)
    if not draft or not draft.get("drafts"):
        abort(400, description="read the client's draft first")
    brief = store.brief(ex.id)

    def step():
        flows.list_start(folder, ex.client, ex.id, draft["file"], draft.get("sheets") or [], draft["drafts"],
                         body.message, body.author.strip(), brief)
        return {"started": True}
    job = current_app.config["JOBS"].submit("list-start", f"Start {ex.client}'s list", step, exercise_id=ex.id)
    return Job.of(job).model_dump(), 202


@bp.post("/message", responses={202: Job})
def message(path: ExercisePath, body: ListMessageIn):
    store, ex = _exercise(path.exercise_id)
    if not body.text.strip():
        abort(400, description="write a message first")
    folder, brief = store.folder(ex.id), store.brief(ex.id)

    def step():
        return flows.list_message(folder, body.text, body.author.strip(), brief=brief)
    job = current_app.config["JOBS"].submit("list", body.text[:60], step, exercise_id=ex.id)
    return Job.of(job).model_dump(), 202


@bp.post("/undo", responses={200: ListState})
def undo(path: ExercisePath):
    store, ex = _exercise(path.exercise_id)
    flows.list_undo(store.folder(ex.id))
    return _state(store.folder(ex.id))


@bp.post("/approve", responses={200: ApproveOut})
def approve(path: ExercisePath, body: ApproveIn):
    """The client approved the list: the current version goes to the bank as its approved list for the round."""
    store, ex = _exercise(path.exercise_id)
    folder = store.folder(ex.id)
    rel = os.path.join(BUILDS, f"{ex.client}_categories_{time.strftime('%Y%m%d-%H%M%S')}.xlsx")
    out = flows.list_approve(folder, body.round, os.path.join(folder, rel))
    return ApproveOut(**{**out, "workbook": rel}).model_dump()
