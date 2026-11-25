"""/api/settings and /api/bank: what the app runs with, and the bank: all past work, with sources
(spec 22 A2). Workbooks are added with their standing; category lists and client records are kept beside
them; each workbook's and list's source can be corrected."""

import dataclasses
import os
import shutil
import tempfile
from dataclasses import asdict
from typing import Dict, List, Literal, Optional

from flask import abort, current_app, send_file
from flask_openapi3 import APIBlueprint, FileStorage, Tag
from pydantic import BaseModel, Field, field_validator

from tendersure import flows

from .jobs_api import Job
from .schemas import Draft, IngestResult
from .workspaces import Invalid, safe_name

bp = APIBlueprint("bank", __name__, url_prefix="/api", abp_tags=[Tag(name="bank")])
REPORTS = ("validation_report.xlsx", "bank.xlsx")
UPLOAD_LABEL = "browser"            # how uploaded workbooks are known in the bank (BankStore.ingest_folder)


class ModelStatus(BaseModel):
    runs: bool = Field(description="whether steps use a model by default")
    why_not: str = Field(description="why not, when they do not (e.g. no key in .env)")
    provider: str
    model: str


class Settings(BaseModel):
    version: str
    home: str = Field(description="where .env, data/ and workspaces/ live")
    model: ModelStatus


class BankStatus(BaseModel):
    path: str
    exists: bool
    workbooks: int
    sheets: int
    questions: int
    lists: int
    clients: List[str]
    last_ingest: Optional[str] = None


Standing = Literal["approved", "generated", "past"]
ListStanding = Literal["draft", "approved", "generated", "past"]


class IngestForm(BaseModel):
    files: List[FileStorage] = Field(description="the workbooks; a file's name may carry its path in the folder")
    standing: Standing = Field(description="approved: the team's final; generated: our output, not yet "
                                           "approved; past: work from before the tool")
    round: str = Field("", description="the round the work belongs to, e.g. 2026 or 2026-2029")
    date: str = Field("", description="when the work was done, as known (YYYY-MM-DD or YYYY)")
    note: str = ""

    _text = field_validator("round", "date", "note", mode="before")(lambda v: "" if v is None else str(v))


class BankSheet(BaseModel):
    name: str
    code: Optional[str] = None
    description: Optional[str] = None
    country: Optional[str] = None
    group: Optional[str] = Field(None, description="from the client's approved category list")
    grade: Optional[str] = Field(None, description="clean, correctable, quarantined or superseded")
    reasons: List[str]
    questions: int


class BankWorkbook(BaseModel):
    hash: str
    name: str
    path: str
    added: str
    standing: Optional[str] = Field(None, description="none: added before sources were kept")
    round: Optional[str] = None
    date: Optional[str] = None
    note: str
    sheets: List[BankSheet]


class BankList(BaseModel):
    id: int
    name: str
    tabs: List[str]
    standing: str
    round: Optional[str] = None
    date: Optional[str] = None
    note: str
    added: str
    categories: int


class BankClient(BaseModel):
    code: str = Field(description="empty: sheets whose code names no client")
    name: str = Field(description="the full name, from the client's record")
    aliases: List[str]
    country: Optional[str] = None
    workbooks: List[BankWorkbook]
    lists: List[BankList]


class BankContents(BaseModel):
    clients: List[BankClient]


class SourceIn(BaseModel):
    standing: Optional[Standing] = None
    round: Optional[str] = None
    date: Optional[str] = None
    note: Optional[str] = None


class ListSourceIn(BaseModel):
    standing: Optional[ListStanding] = None
    round: Optional[str] = None
    date: Optional[str] = None
    note: Optional[str] = None


class ClientIn(BaseModel):
    name: str = ""
    aliases: List[str] = []
    country: Optional[str] = None


class ClientOut(BaseModel):
    code: str
    name: str
    aliases: List[str]
    country: Optional[str] = None


class ListFileForm(BaseModel):
    file: FileStorage


class ListTabs(BaseModel):
    tabs: List[str] = Field(description="the workbook's visible tabs; none for a CSV")


class ListForm(BaseModel):
    file: FileStorage
    client: str
    standing: ListStanding = Field(description="draft: the client's draft as written; approved: the team's "
                                               "final list; generated: ours, not yet approved; past")
    tabs: List[str] = Field([], description="read as one list; none: the first tab with a list")
    round: str = ""
    date: str = ""
    note: str = ""

    _text = field_validator("client", "round", "date", "note", mode="before")(lambda v: "" if v is None else str(v))


class ListAdded(BaseModel):
    id: int
    categories: int
    groups: List[str]


class ListItems(BaseModel):
    items: List[Draft]


class HashPath(BaseModel):
    file_hash: str


class ListPath(BaseModel):
    list_id: int


class ClientPath(BaseModel):
    code: str


class ReportPath(BaseModel):
    name: str


@bp.get("/settings", responses={200: Settings})
def settings():
    from .app import VERSION
    return Settings(version=VERSION, home=flows.current().home,
                    model=ModelStatus(**asdict(flows.model_status()))).model_dump()


@bp.get("/bank", responses={200: BankStatus})
def bank():
    return BankStatus(**asdict(flows.bank_status())).model_dump()


def _relative(name: str) -> str:
    """A path inside the picked folder ('2025/ERCS.xlsx'), each part checked; Invalid otherwise."""
    parts = (name or "").replace("\\", "/").split("/")
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        raise Invalid(f"'{name}' is not a path inside the folder")
    for p in parts[:-1]:
        safe_name(p + ".xlsx")                      # a folder name follows the file-name rule
    if not safe_name(parts[-1]).lower().endswith(".xlsx"):
        raise Invalid(f"'{parts[-1]}': the bank takes .xlsx workbooks")
    return os.path.join(*parts)


@bp.post("/bank/ingest", responses={202: Job})
def ingest(form: IngestForm):
    """Add workbooks to the bank, as a job. Workbooks uploaded again under the same path replace
    their earlier version, as a re-ingest of the folder does."""
    store = current_app.config["WORKSPACES"]
    try:
        names = [_relative(f.filename) for f in form.files if not os.path.basename(f.filename).startswith("~$")]
    except Invalid as e:
        abort(400, description=str(e))
    if not names:
        abort(400, description="no .xlsx workbooks in the upload")
    os.makedirs(os.path.join(store.root, ".staging"), exist_ok=True)
    staging = tempfile.mkdtemp(prefix="ingest-", dir=os.path.join(store.root, ".staging"))
    for f, rel in zip([f for f in form.files if not os.path.basename(f.filename).startswith("~$")], names):
        os.makedirs(os.path.dirname(os.path.join(staging, rel)), exist_ok=True)
        f.save(os.path.join(staging, rel))

    def step(source):
        try:
            p = flows.current()
            return IngestResult.of(flows.ingest(staging, p.bank, p.reports, source, UPLOAD_LABEL)).model_dump()
        finally:
            shutil.rmtree(staging, ignore_errors=True)  # the bank keeps each workbook's bytes
    source = flows.Source(form.standing, form.round.strip() or None, form.date.strip() or None, form.note.strip())
    job = current_app.config["JOBS"].submit("ingest", f"Add {len(names)} workbook(s) to the bank ({form.standing})",
                                            lambda: step(source))
    return Job.of(job).model_dump(), 202


@bp.get("/bank/reports/<name>")
def report(path: ReportPath):
    """validation_report.xlsx or bank.xlsx, as the last ingest wrote them."""
    p = os.path.join(flows.current().reports, path.name)
    if path.name not in REPORTS or not os.path.isfile(p):
        abort(404, description=f"no report '{path.name}' yet: add workbooks to the bank first")
    return send_file(p, as_attachment=True, download_name=path.name)


# --- what the bank holds, and its records (spec 22 A2) ---------------------------------------------------

def _missing(fn, *args, **kw):
    """A flow that names something the bank does not hold answers 404, other refusals 422."""
    try:
        return fn(*args, **kw)
    except flows.FlowError as e:
        abort(404 if str(e).startswith("no ") else 422, description=str(e))


@bp.get("/bank/contents", responses={200: BankContents})
def contents():
    """By client: its record, its workbooks (source, each sheet's grade) and its category lists."""
    return BankContents(clients=flows.bank_contents()).model_dump()


@bp.patch("/bank/workbooks/<file_hash>", responses={200: BankContents})
def workbook_source(path: HashPath, body: SourceIn):
    """Correct a workbook's source. A new standing grades every sheet again."""
    _missing(flows.set_workbook_source, path.file_hash, body.standing, body.round, body.date, body.note)
    return contents()


@bp.put("/bank/clients/<code>", responses={200: ClientOut})
def client_record(path: ClientPath, body: ClientIn):
    """A client's record: its full name and the other names it is written by. Model calls hide them all;
    the check flags them in another client's workbook."""
    rec = _missing(flows.set_client, path.code, body.name, body.aliases, body.country)
    return ClientOut(**dataclasses.asdict(rec)).model_dump()


def _saved(f: FileStorage) -> str:
    name = safe_name(os.path.basename(f.filename or ""))
    if not name.lower().endswith((".xlsx", ".csv")):
        raise Invalid(f"'{name}': a category list is an .xlsx workbook or a .csv file")
    folder = tempfile.mkdtemp(prefix="list-", dir=_staging())
    p = os.path.join(folder, name)
    f.save(p)
    return p


def _staging() -> str:
    root = os.path.join(current_app.config["WORKSPACES"].root, ".staging")
    os.makedirs(root, exist_ok=True)
    return root


@bp.post("/bank/lists/tabs", responses={200: ListTabs})
def list_tabs(form: ListFileForm):
    """The visible tabs of a list's workbook, to choose the ones read as one list."""
    try:
        p = _saved(form.file)
    except Invalid as e:
        abort(400, description=str(e))
    try:
        return ListTabs(tabs=flows.draft_tabs(p)).model_dump()
    finally:
        shutil.rmtree(os.path.dirname(p), ignore_errors=True)


@bp.post("/bank/lists", responses={201: ListAdded})
def add_list(form: ListForm):
    """Store a category list as written, with its client and source. The same file and tabs again replace it."""
    try:
        p = _saved(form.file)
    except Invalid as e:
        abort(400, description=str(e))
    try:
        source = flows.Source(form.standing, form.round.strip() or None, form.date.strip() or None,
                              form.note.strip(), form.client.strip().upper())
        got = flows.add_list(p, source, [t for t in form.tabs if t])
    finally:
        shutil.rmtree(os.path.dirname(p), ignore_errors=True)
    return ListAdded(**got).model_dump(), 201


@bp.get("/bank/lists/<int:list_id>", responses={200: ListItems})
def list_items(path: ListPath):
    return ListItems(items=_missing(flows.list_items, path.list_id)).model_dump()


@bp.patch("/bank/lists/<int:list_id>", responses={200: BankContents})
def list_source(path: ListPath, body: ListSourceIn):
    _missing(flows.set_list_source, path.list_id, body.standing, body.round, body.date, body.note)
    return contents()


@bp.delete("/bank/lists/<int:list_id>", responses={200: BankContents})
def remove_list(path: ListPath):
    """Take a list out of the bank (a list added by mistake). Its file is not kept anywhere else."""
    _missing(flows.remove_list, path.list_id)
    return contents()
