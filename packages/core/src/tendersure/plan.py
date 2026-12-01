"""The sheet plan: what one criteria sheet will hold, and the marks maths on it.

A `Plan` is the sheet before it is written: its target category, the rows copied
or added (each with where it came from and why it changed), and the marks.
These functions move marks so a sheet keeps its sections' weights and totals
exactly 100 (`TOTAL_MARKS`), in whole marks by largest remainder, and add or
drop rows. They know no client: the body of TenderSure (spec 22 A).
"""

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .parser import Row, Sheet, StructuralRow, section_key
from .schema import LAYOUT, SECTION_KEYS, TOTAL_MARKS
from .similarity import Match
from .trust import context_key
from .validate import Finding, validate_sheet


REUSED = "reused unchanged"


ADAPTED = "adapted"


NEW = "newly drafted"


@dataclass
class Target:
    code: str
    description: str
    client: str
    group: Optional[str] = None
    client_name: Optional[str] = None   # how the client is named in text; defaults to `client`
    sub_categories: List[str] = field(default_factory=list)
    requirements: str = ""          # the client's stated requirements for this category, if any
    eligibility: List[str] = field(default_factory=list)    # documents the Eligibility section asks for
    gate_question: bool = False     # the business-type question gates the sheet
    applies_to: List[str] = field(default_factory=list)     # business types the category accepts
    licence: List[str] = field(default_factory=list)        # the draft's requirement columns (spec 07)
    hr: List[str] = field(default_factory=list)
    technical: List[str] = field(default_factory=list)
    brief: str = ""                 # the client's brief for the run (spec 07 B), read first by the model
    client_rules: list = field(default_factory=list)   # spec 12 C: applied first among the template rules
    country: str = ""               # ISO code (ET, KE): past sheets from this country come first (spec 12 S)

    @property
    def name_in_text(self) -> str:
        return self.client_name or self.client


@dataclass
class PlannedRow:
    kind: str                       # question | subtotal | total
    row: Optional[Row] = None       # for questions
    origin: str = REUSED
    source: str = ""                # sheet!row it came from
    needs_reading: bool = False
    notes: List[str] = field(default_factory=list)
    section_label: Optional[str] = None   # label written in column B (first row of a section)
    ctx_key: str = ""               # question key in context (trust.context_key)
    client: Optional[str] = None    # client whose sheet the row was copied from
    contested: List[Tuple[str, dict]] = field(default_factory=list)  # (field, values seen) without a convention
    weight_hint: float = 0.0        # donor marks for an inserted row; used when a split is applied
    scores_hint: Optional[str] = None  # donor option scores for an inserted row
    freed: Optional[Tuple[str, float]] = None  # (section, its marks before) when the row's marks moved off it

    def note(self, msg: str, adapted: bool = True):
        self.notes.append(msg)
        if adapted and self.origin == REUSED:
            self.origin = ADAPTED


@dataclass
class Suggestion:
    section: str
    row: Row
    source: str
    reason: str
    text_score: float = 0.0         # how closely the donor's description matches the target


@dataclass
class Plan:
    target: Target
    skeleton: Match
    matches: List[Match]
    rows: List[PlannedRow]
    n_columns: int
    suggestions: List[Suggestion] = field(default_factory=list)
    marks_source: Dict[str, str] = field(default_factory=dict)
    marks_alternatives: Dict[str, Dict[str, float]] = field(default_factory=dict)
    findings: List[Finding] = field(default_factory=list)
    dropped: List[Tuple[PlannedRow, str]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    same_category: bool = False     # built from the client's own sheet for this category
    weak_match: bool = False        # the source shares little with this category (kind/client only)
    proposal: Optional[dict] = None  # model proposal (selectors.py), applied only through review
    benchmark: Optional[dict] = None  # the client's tab it is compared with (benchmark.reference)
    fixed_sections: set = field(default_factory=set)  # marks the client set itself: no rebalance moves them (spec 14)

    @property
    def questions(self) -> List[PlannedRow]:
        return [p for p in self.rows if p.kind == "question"]

    def section_marks(self) -> Dict[str, Tuple[float, float, float]]:
        out: Dict[str, List[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
        for p in self.questions:
            k = section_key(p.row.section)
            out[k][0] += p.row.marks or 0
            out[k][1] += p.row.system or 0
            out[k][2] += p.row.compliance or 0
        return {k: tuple(v) for k, v in out.items()}

    def total(self) -> float:
        return sum(p.row.marks or 0 for p in self.questions)


def set_field(r: Row, fld: str, value):
    if fld == "answer_type":
        r.answer_type = int(value)
    elif fld == "mandatory":
        r.mandatory = value if isinstance(value, bool) else str(value).lower() in ("true", "yes", "1")
    elif fld == "upload_flag":
        r.attachment = value in ("attachment", "both")
        r.compliance_attach = value in ("compliance", "both")


class MarksError(ValueError):
    pass


def _largest_remainder(weights: List[float], total: int) -> List[int]:
    s = sum(weights)
    if s <= 0:
        return [0] * len(weights)
    raw = [w * total / s for w in weights]
    out = [int(x) for x in raw]
    order = sorted(range(len(raw)), key=lambda i: -(raw[i] - out[i]))
    for i in order[: total - sum(out)]:
        out[i] += 1
    return out


def _rescale_scores(r: Row, new_marks: float, original: Optional[str] = None):
    """Scale option scores so the best option equals the row's new marks.

    `original` is the donor's score string for an inserted row whose scores
    were zeroed on insertion; its shape is what gets scaled.
    """
    try:
        vals = [float(s) for s in r.score_list()]
        if (not vals or max(vals) <= 0) and original:
            vals = [float(s) for s in original.split(",") if s.strip()]
    except ValueError:
        return
    if not vals or max(vals) <= 0:
        return
    k = new_marks / max(vals)
    r.option_scores = ",".join(f"{round(v * k):g}" for v in vals)


def apply_section_marks(plan: Plan, split: Dict[str, float], source: str = "reviewer", share_unscored: bool = False):
    """Set a section's total marks, spreading them over its scored rows.

    Rows keep their System/Compliance placement; option scores are rescaled so
    the best option still equals the row's marks. A section with no scored
    rows cannot take marks - that needs a question added, which is a human
    call - unless the team sets the split itself (`share_unscored`): then the
    section's rows that can be scored (uploads, Yes/No, selections) share the
    marks equally.
    """
    for key, target_marks in split.items():
        rows = [p for p in plan.questions if section_key(p.row.section) == key]
        scored = [p for p in rows if (p.row.marks or 0) > 0 or p.weight_hint > 0]
        if not rows:
            raise MarksError(f"section '{key}' is not in this sheet")
        if target_marks and not scored and share_unscored:
            scored = [p for p in rows if p.row.answer_type in (2, 3, 4, 5)]
            for p in scored:
                p.weight_hint = 1.0                       # equal shares
        if target_marks and not scored:
            raise MarksError(f"section '{key}' has no scored rows to carry {target_marks:g} marks")
        if share_marks(scored, target_marks, f"section split from {source}"):
            plan.marks_source[key] = source


def share_marks(scored: List[PlannedRow], target_marks: float, why: str) -> bool:
    """Spread `target_marks` over rows in proportion to their marks (else their weight hints),
    in whole marks. False when they already carry exactly that."""
    weights = [(p.row.marks or 0) or p.weight_hint for p in scored]
    if all((p.row.marks or 0) == w for p, w in zip(scored, weights)) and abs(sum(weights) - target_marks) < 1e-9:
        return False
    new = _largest_remainder(weights, int(round(target_marks)))
    for p, m in zip(scored, new):
        r = p.row
        old = r.marks or 0
        r.marks = float(m)
        if r.compliance_attach or (r.compliance is not None and r.system is None):
            r.compliance, r.system = float(m), None
        else:
            r.system, r.compliance = float(m), None
        if r.answer_type in (2, 3):
            _rescale_scores(r, m, p.scores_hint)
        p.note(f"marks {old:g} -> {m} ({why})")
    return True


def keep_section_totals(plan: Plan, before: Dict[str, float], why: str) -> List[str]:
    """After rows are removed or added, give each section back the marks it had.

    Returns the sections that could not be restored (no scored rows left),
    which need a human marks decision.
    """
    problems = []
    after = {k: v[0] for k, v in plan.section_marks().items()}
    for key, marks in before.items():
        if marks and abs(after.get(key, 0) - marks) > 1e-9:
            try:
                apply_section_marks(plan, {key: marks}, f"section total kept after {why}")
            except MarksError as e:
                problems.append(str(e))
    return problems


def drop_empty_sections(plan: Plan):
    """Remove subtotal rows left with no questions above them."""
    keep, since = [], 0
    for p in plan.rows:
        if p.kind == "subtotal" and since == 0:
            continue
        keep.append(p)
        since = since + 1 if p.kind == "question" else 0
    plan.rows = keep


def spread_marks(plan: Plan, freed: float, why: str) -> Dict[str, float]:
    """Spread marks freed by a removed section over the remaining scored
    sections, in proportion to their marks. Returns the new section split."""
    current = {k: v[0] for k, v in plan.section_marks().items() if v[0] > 0}
    if not current:
        raise MarksError(f"{plan.target.code}: no scored sections left to take {freed:g} marks")
    keys = list(current)
    total = int(round(sum(current.values()) + freed))
    new = dict(zip(keys, _largest_remainder([current[k] for k in keys], total)))
    apply_section_marks(plan, {k: float(v) for k, v in new.items()}, why)
    return new


def rebalance_others(plan: Plan, fixed: set, why: str) -> Optional[str]:
    """Bring a sheet back to 100 when the client set some sections' marks itself (spec 14): the
    difference is spread over the other scored sections in proportion, the fixed ones untouched."""
    t = plan.total()
    if abs(t - TOTAL_MARKS) < 1e-6:
        return None
    fixed = set(fixed) | plan.fixed_sections
    current = {k: v[0] for k, v in plan.section_marks().items() if v[0] > 0 and k not in fixed}
    if not current:
        note = f"marks: the sheet totals {t:g} after {why}, and no other section can take the difference"
        plan.notes.append(note)
        return note
    keys = list(current)
    new = dict(zip(keys, _largest_remainder([current[k] for k in keys],
                                            int(round(sum(current.values()) + TOTAL_MARKS - t)))))
    apply_section_marks(plan, {k: float(v) for k, v in new.items()}, why)
    note = (f"marks rebalanced to {TOTAL_MARKS} after {why}: {TOTAL_MARKS - t:+g} spread over the other "
            f"sections in proportion ({', '.join(f'{k} {v:g}' for k, v in new.items())})")
    plan.notes.append(note)
    return note


def rebalance_to_100(plan: Plan, why: str, target: float = TOTAL_MARKS) -> Optional[str]:
    """Bring a sheet back to 100 after removals left marks with nowhere to go.

    The missing (or surplus) marks are spread over the scored sections in
    proportion to the marks the client already gave them, so the client's own
    weighting is kept. Returns a note, or None if the sheet was already at 100.
    `target` is lower when a client rule's added question brings the rest later (spec 17 A).
    """
    t = plan.total()
    if abs(t - target) < 1e-6:
        return None
    new = spread_marks(plan, target - t, why)
    note = (f"marks rebalanced to {target:g} after {why}: {target - t:+g} spread over the "
            f"other sections in proportion ({', '.join(f'{k} {v:g}' for k, v in new.items())})")
    plan.notes.append(note)
    return note


def check_total(plan: Plan):
    t = plan.total()
    if abs(t - TOTAL_MARKS) > 1e-6:
        marks = plan.section_marks()
        detail = ", ".join(f"{k} {v[0]:g}" for k, v in marks.items() if v[0])
        raise MarksError(f"{plan.target.code}: marks total {t:g}, not {TOTAL_MARKS} ({detail})")


def to_sheet(plan: Plan) -> Sheet:
    """The plan as a parsed Sheet, so the same validator runs on output as on input."""
    s = Sheet(source_file="<generated>", name=plan.target.code, title=f"{plan.target.code}: {plan.target.description}",
              code=plan.target.code, description=plan.target.description, client=plan.target.client,
              header_row=4, n_columns=plan.n_columns)
    running = [0.0, 0.0, 0.0]
    xr = 5
    for p in plan.rows:
        if p.kind == "question":
            r = deepcopy(p.row)
            r.excel_row, r.sheet, r.source_file = xr, s.name, s.source_file
            s.rows.append(r)
            running = [running[0] + (r.marks or 0), running[1] + (r.system or 0),
                       running[2] + (r.compliance or 0)]
        elif p.kind == "subtotal":
            s.structural.append(StructuralRow(s.name, xr, "Sub Total", *running))
            running = [0.0, 0.0, 0.0]
        else:
            tot = [sum(r.marks or 0 for r in s.rows), sum(r.system or 0 for r in s.rows),
                   sum(r.compliance or 0 for r in s.rows)]
            s.structural.append(StructuralRow(s.name, xr, "Total Marks", *tot))
        xr += 1
    return s


def _canonical_index(key: str) -> int:
    keys = [k for _, k in SECTION_KEYS]
    return keys.index(key) if key in keys else len(keys)


def insert_rows(plan: Plan, section: str, new_rows: List[Row], origin: str, source: str,
                reason: str, section_label: Optional[str] = None):
    """Insert rows at the end of a section (before its subtotal, if any).

    If the sheet has no such section, one is created in canonical position
    with its own subtotal row. Inserted rows arrive with zero marks and the
    donor's marks kept as a weight hint; a marks split puts real marks on them.
    """
    idx = None
    for i, p in enumerate(plan.rows):
        if p.kind == "question" and section_key(p.row.section) == section:
            idx = i
    created = idx is None
    if created:
        pos = _canonical_index(section)
        start = next((i for i, p in enumerate(plan.rows)
                      if p.kind == "question" and _canonical_index(section_key(p.row.section)) > pos),
                     None)
        if start is None:
            start = next(i for i, p in enumerate(plan.rows) if p.kind == "total")
        label = section_label or new_rows[0].section or section
        plan.rows.insert(start, PlannedRow(kind="subtotal", source="new section"))
        idx = start - 1
    else:
        label = plan.rows[idx].row.section
    # Inserted rows join the Sub Section of the row above, so its merged block
    # is not split (a drafted row has none; a donor's may be named differently).
    above = None if created else plan.rows[idx].row
    for j, r in enumerate(new_rows):
        r.section = label
        if above is not None:
            r.sub_section = above.sub_section
        else:
            r.sub_section = new_rows[0].sub_section or "N/A"
        hint = r.marks or 0.0
        scores_hint = r.option_scores
        r.marks = 0.0 if r.marks is not None else None
        if r.system:
            r.system = 0.0
        if r.compliance:
            r.compliance = 0.0
        if r.answer_type in (2, 3) and r.score_list():
            r.option_scores = ",".join("0" for _ in r.score_list())
        p = PlannedRow(kind="question", row=r, origin=origin, source=source, needs_reading=True,
                       notes=[reason] + ([f"marks 0 for now (donor gave {hint:g}); set the section split"]
                                         if hint else []),
                       weight_hint=hint, scores_hint=scores_hint,
                       section_label=label if (created and j == 0) else None)
        plan.rows.insert(idx + 1 + j, p)
    plan.findings = validate_sheet(to_sheet(plan))


def drop_row(plan: Plan, index: int, reason: str):
    p = plan.rows[index]
    if p.kind != "question":
        raise ValueError("only question rows can be dropped")
    if p.section_label:
        nxt = next((q for q in plan.rows[index + 1:] if q.kind == "question"), None)
        if nxt is not None and nxt.row.section == p.row.section:
            nxt.section_label = p.section_label
    del plan.rows[index]
    plan.dropped.append((p, reason))


def _ordered_rows(sheet: Sheet):
    items = [("question", r.excel_row, r) for r in sheet.rows]
    items += [("total" if "total marks" in s.label.lower() else "subtotal", s.excel_row, s)
              for s in sheet.structural]
    return sorted(items, key=lambda x: x[1])


def from_sheet(source: Match, target: Target) -> Plan:
    """A plan that copies the source sheet as it is: every question unchanged (REUSED, with the cell it came
    from), its sections, sub totals and total, and its marks. What to change in it is the brain's call; this
    only makes the copy (spec 22: the draft builder copies the source, then applies what the brief and the
    comments ask)."""
    sk = source.sheet
    rows: List[PlannedRow] = []
    last_section = None
    for kind, xr, obj in _ordered_rows(sk):
        if kind != "question":
            rows.append(PlannedRow(kind=kind, source=f"{sk.name}!r{xr}"))
            continue
        p = PlannedRow(kind="question", row=deepcopy(obj), source=f"{sk.name}!r{xr}", client=sk.client,
                       ctx_key=context_key(sk.rows, sk.rows.index(obj)))
        if p.row.section != last_section:
            p.section_label = last_section = p.row.section
        rows.append(p)
    plan = Plan(target=target, skeleton=source, matches=[source], rows=rows, n_columns=len(LAYOUT))
    plan.marks_source = {key: sk.name for key in plan.section_marks()}
    plan.findings = validate_sheet(to_sheet(plan))
    return plan


# --- a plan kept on disk (a draft's versions) --------------------------------------------------------------

def plan_to_dict(plan: Plan) -> dict:
    """What a plan needs to be built again: its target, the bank sheet it was copied from (by its bank name;
    the writer takes the client's styling from it), every row with where it came from and why it changed,
    and the sections whose marks were set on purpose."""
    from dataclasses import asdict
    return {
        "target": asdict(plan.target),
        "skeleton": {"sheet": plan.skeleton.sheet.name, "score": plan.skeleton.score,
                     "text_score": plan.skeleton.text_score, "reasons": list(plan.skeleton.reasons)},
        "rows": [{"kind": p.kind, "row": asdict(p.row) if p.row else None, "origin": p.origin, "source": p.source,
                  "notes": list(p.notes), "section_label": p.section_label, "client": p.client,
                  "weight_hint": p.weight_hint, "scores_hint": p.scores_hint} for p in plan.rows],
        "n_columns": plan.n_columns,
        "notes": list(plan.notes),
        "marks_source": dict(plan.marks_source),
        "fixed_sections": sorted(plan.fixed_sections),
    }


def plan_from_dict(d: dict, sheets: Dict[str, Sheet]) -> Plan:
    """`sheets`: the bank's, by name; the plan's source must be among them."""
    sk = d["skeleton"]
    if sk["sheet"] not in sheets:
        raise KeyError(f"the bank no longer holds {sk['sheet']}, the sheet {d['target']['code']} was copied from")
    source = Match(sheets[sk["sheet"]], sk["score"], sk["text_score"], list(sk.get("reasons") or []))
    rows = [PlannedRow(kind=r["kind"], row=Row(**r["row"]) if r["row"] else None, origin=r["origin"],
                       source=r["source"], notes=list(r["notes"]), section_label=r["section_label"],
                       client=r["client"], weight_hint=r["weight_hint"], scores_hint=r["scores_hint"])
            for r in d["rows"]]
    plan = Plan(target=Target(**d["target"]), skeleton=source, matches=[source], rows=rows,
                n_columns=d["n_columns"], notes=list(d["notes"]), marks_source=dict(d["marks_source"]))
    plan.fixed_sections = set(d["fixed_sections"])
    plan.findings = validate_sheet(to_sheet(plan))
    return plan
