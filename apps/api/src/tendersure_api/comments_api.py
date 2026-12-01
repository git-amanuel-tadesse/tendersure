"""/api/comments: comments stored as content (spec 22 D2). Only the team writes them; each names who
said it. A comment is never turned into code: each build applies the ones that are on."""

import dataclasses
from typing import List, Literal, Optional

from flask import abort
from flask_openapi3 import APIBlueprint, Tag
from pydantic import BaseModel, Field

from tendersure import flows

bp = APIBlueprint("comments", __name__, url_prefix="/api", abp_tags=[Tag(name="comments")])


class PinModel(BaseModel):
    sheet: str = Field(description="the sheet's code, e.g. PSI-ET-2026-033")
    question: Optional[str] = Field(None, description="the question's wording; none: the whole sheet")


class CommentOut(BaseModel):
    id: str
    text: str = Field(description="the words, as said")
    said_by: str = Field(description="the client, or a team member")
    written_by: str
    said_at: Optional[str] = None
    added_at: str
    client: Optional[str] = Field(None, description="none: every client (the team's template rules)")
    job: Optional[str] = Field(None, description="a specific comment's job (exercise id)")
    pin: Optional[PinModel] = None
    kind: Literal["pattern", "specific"]
    on: bool
    origin: str = Field(description="the round or document it came from")
    note: str
    about: Literal["criteria", "list", ""] = Field(description="the deliverable it is about; empty: both")

    @classmethod
    def of(cls, c: "flows.Comment"):
        return cls.model_validate(dataclasses.asdict(c))


class CommentList(BaseModel):
    comments: List[CommentOut]


class CommentIn(BaseModel):
    text: str
    said_by: str = "team"
    written_by: str = ""
    said_at: Optional[str] = None
    client: Optional[str] = None
    job: Optional[str] = None
    pin: Optional[PinModel] = None
    kind: Literal["pattern", "specific"] = "pattern"
    on: bool = True
    origin: str = ""
    note: str = ""
    about: Literal["criteria", "list", ""] = ""


class CommentChange(BaseModel):
    text: Optional[str] = None
    said_by: Optional[str] = None
    said_at: Optional[str] = None
    client: Optional[str] = None
    job: Optional[str] = None
    pin: Optional[PinModel] = None
    kind: Optional[Literal["pattern", "specific"]] = None
    on: Optional[bool] = None
    origin: Optional[str] = None
    note: Optional[str] = None
    about: Optional[Literal["criteria", "list", ""]] = None


class CommentQuery(BaseModel):
    client: Optional[str] = Field(None, description="this client's comments and those for every client")
    job: Optional[str] = Field(None, description="with client: what a build of this job applies")
    about: Literal["criteria", "list"] = Field("criteria", description="with job: the deliverable built")


class CommentPath(BaseModel):
    comment_id: str


def _call(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except flows.FlowError as e:
        abort(404 if str(e).startswith("no comment") else 422, description=str(e))


@bp.get("/comments", responses={200: CommentList})
def list_comments(query: CommentQuery):
    cs = flows.comments_for_job(query.client, query.job, about=query.about) if query.job \
        else flows.list_comments(query.client)
    return CommentList(comments=[CommentOut.of(c) for c in cs]).model_dump()


@bp.post("/comments", responses={201: CommentOut})
def add_comment(body: CommentIn):
    d = body.model_dump()
    d["pin"] = flows.Pin(**d["pin"]) if d["pin"] else None
    return CommentOut.of(_call(flows.add_comment, flows.Comment(**d))).model_dump(), 201


@bp.patch("/comments/<comment_id>", responses={200: CommentOut})
def change_comment(path: CommentPath, body: CommentChange):
    """Change the words or context, or switch it on or off. Fields left out stay as they are."""
    changes = body.model_dump(exclude_unset=True)
    return CommentOut.of(_call(flows.change_comment, path.comment_id, **changes)).model_dump()


@bp.delete("/comments/<comment_id>", responses={204: None})
def remove_comment(path: CommentPath):
    """Delete a comment typed by mistake; one that no longer applies is switched off instead."""
    _call(flows.remove_comment, path.comment_id)
    return "", 204
