"""The API's shapes (spec 06 M2): pydantic models mapped from the flows'
dataclasses. Core keeps plain dataclasses and never learns about JSON; the
OpenAPI document - and the web app's generated types - come from these.

Each model mirroring a core type lists exactly that type's fields (a test
fails when they drift apart) and maps both ways: `of(obj)` and `core()`.

"""

import copy
import dataclasses
from typing import ClassVar, Dict, List, Optional

from pydantic import BaseModel, Field

from tendersure import flows


class CoreModel(BaseModel):
    """A pydantic mirror of one core dataclass."""
    CORE: ClassVar[type]

    @classmethod
    def of(cls, obj):
        return cls.model_validate(dataclasses.asdict(obj))

    def core(self):
        # read the fields, not model_dump(): that would evaluate the derived
        # values, which are themselves computed from core()
        return self.CORE(**{f.name: copy.deepcopy(getattr(self, f.name)) for f in dataclasses.fields(self.CORE)})


class Draft(CoreModel):
    """A row of a client's draft category list."""
    CORE: ClassVar[type] = flows.Draft
    id: str = Field(description="the draft's own number, or r<row> when it has none")
    description: str
    group: Optional[str] = None
    sub_categories: List[str] = []
    licence: List[str] = Field([], description="the draft's licence / contractor level items")
    hr: List[str] = Field([], description="the draft's key staff items")
    technical: List[str] = Field([], description="the draft's technical documents and equipment")
    individual: bool = Field(False, description="the row says Individual Consultants may apply")
    notes: List[str] = Field([], description="questions for the client found while reading the row")
    codes: List[str] = Field([], description="the platform's codes for the category, e.g. QED G0028")


# --- step results ---------------------------------------------------------------

class IngestResult(BaseModel):
    added: int
    sheets_added: int
    unchanged: int
    replaced: int
    sheets: int
    questions: int
    findings: Dict[str, int]
    tiers: Dict[str, int]
    bank_questions: int
    conflicts: int
    reports: Dict[str, str]

    @classmethod
    def of(cls, r: "flows.IngestResult"):
        return cls.model_validate(dataclasses.asdict(r))


