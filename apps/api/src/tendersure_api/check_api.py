"""/api/exercises/<id>/check: check an uploaded workbook (spec 22 C) - the platform's rules, the template,
the codes - as a job. The report is written to the exercise's checks/ folder; the workbook itself is never
changed."""

import os
from collections import Counter
from typing import Dict, Optional

from flask import abort, current_app
from flask_openapi3 import APIBlueprint, Tag
from pydantic import BaseModel, Field

from tendersure import flows

from .exercises import ExercisePath
from .jobs_api import Job
from .workspaces import NotFound

bp = APIBlueprint("check", __name__, url_prefix="/api/exercises/<exercise_id>/check", abp_tags=[Tag(name="check")])
CHECKS = "checks"


class CheckIn(BaseModel):
    file: str = Field(description="the uploaded workbook to check, e.g. uploads/PSI-ET-2026 edited.xlsx")
    against: Optional[str] = Field(None, description="the workbook as generated: what changed since is listed")


class CheckOut(BaseModel):
    errors: int
    warnings: int
    report: str = Field(description="the findings workbook, in the exercise's files")
    error_rules: Dict[str, int] = Field({}, description="how many errors each rule found")


def _resolve(eid: str, rel: Optional[str]) -> Optional[str]:
    if not rel:
        return None
    try:
        return current_app.config["WORKSPACES"].resolve(eid, rel)
    except NotFound as e:
        abort(404, description=str(e))


@bp.post("", responses={202: Job})
def check(path: ExercisePath, body: CheckIn):
    """Check an uploaded workbook, as a job; its result is a CheckOut."""
    eid = path.exercise_id
    store = current_app.config["WORKSPACES"]
    try:
        ex = store.get(eid)
    except NotFound as e:
        abort(404, description=str(e))
    workbook, against = _resolve(eid, body.file), _resolve(eid, body.against)
    if not workbook.lower().endswith(".xlsx"):
        abort(400, description="only .xlsx workbooks can be checked")
    rel = os.path.join(CHECKS, os.path.splitext(os.path.basename(workbook))[0] + "_check.xlsx")
    out = os.path.join(store.folder(eid), rel)

    def step():
        r = flows.check(workbook, ex.client, None, against, out)
        rules = Counter(f.rule for f in r.findings if f.severity == "error")
        return CheckOut(errors=r.errors, warnings=r.warnings, report=rel, error_rules=dict(rules)).model_dump()
    job = current_app.config["JOBS"].submit("check", f"Check {os.path.basename(workbook)}", step, exercise_id=eid)
    return Job.of(job).model_dump(), 202
