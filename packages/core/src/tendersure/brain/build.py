"""The draft's machinery (spec 22 D): the first version and the edits the agent's tools make (brain/agent.py).

The first version comes from the team's meeting draft when there is one: the criteria the team drafted with
the client, uploaded as a workbook whose tabs are usually written per group of categories ("General",
"ICT"...). Every category takes the tab of its group; the system proposes which tab fits which group (by
the tab's name and the questions only it has) and the team confirms. Without a meeting draft, every
category is copied from the closest past sheet in the bank (the matcher says why). Either way another
client's name in a copied question becomes this client's. Then the agent changes it with these abilities,
none of which names a client:

  remove   drop questions                       reword   change a question's words
  add      add a question to a section          set      set fields (marks, answer type, options, flags...)
  move     move questions to another section    limit    keep at most n questions in a section
  fix      a template fixer: marks columns, upload flags, option scores, eligibility flag, acronyms, short
           names taken from the same question in past work (repeated acronyms in a sheet are numbered)
  source   copy some categories again from another past sheet, chosen by country or client, or only one
           section of them, its questions and their marks

Every change records the message it answers and why. A sheet whose marks no longer total 100 is
rebalanced over the sections nobody set.
"""

import re
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from ..acronyms import acronym_for
from ..parser import Row, Sheet, normalise, parse_workbook, section_key
from ..plan import (NEW, MarksError, Plan, Target, drop_row, from_sheet, insert_rows, rebalance_others,
                    rebalance_to_100)
from ..privacy import client_aliases
from ..schema import TOTAL_MARKS
from ..similarity import Match, TfidfEmbedder, cosine, tokens
from ..validate import fix_marks_columns, fix_option_scores, fix_upload_flags
from .comments import Comment
from .matcher import Candidate, Matcher, Want

FIXES = ("marks_columns", "upload_flags", "option_scores", "eligibility_flag", "acronyms", "short_names")
ACTIONS = ("remove", "reword", "add", "set", "move", "limit", "fix", "source")
SETTABLE = {"marks": float, "answer_type": int, "mandatory": bool, "attachment": bool, "compliance_attach": bool,
            "eligibility": bool, "options": str, "option_scores": str, "archive_short_name": str, "acronym": str,
            "gate_question": bool, "applies_to": str, "verify_against": str, "sub_section": str}


@dataclass
class Category:
    number: int
    description: str
    group: Optional[str] = None
    sub_categories: List[str] = field(default_factory=list)
    individual: bool = False            # the list says individual consultants may apply, besides firms


@dataclass
class Job:
    client: str
    prefix: str                         # the sheet codes', e.g. "AAA-ET-2026-"
    categories: List[Category]
    round: Optional[str] = None
    id: Optional[str] = None            # the exercise: its specific comments apply
    client_name: str = ""               # how the client is named in question text (default: the code)
    leave_out_own_round: bool = False   # a replay: the client's own sheets of this round are never a source
    draft: Optional[str] = None         # the meeting draft the first version came from (a file of the exercise)

    def code(self, number: int) -> str:
        sep = "-" if self.prefix and self.prefix[-1].isalnum() else ""
        return f"{self.prefix}{sep}{number:03d}"


@dataclass
class Change:
    sheet: str
    what: str                           # removed | reworded | added | set | moved | fixed | named | marks
    question: str
    detail: str
    because: str                        # a comment's id, or "body"
    why: str = ""                       # the model's reason for the operation, shown at review


@dataclass
class Translation:
    """Operations to apply, and what they are for."""
    understood: str
    operations: List[dict]
    question: str = ""                  # when it could not settle the comment: one question for the team


@dataclass
class Landing:
    comment: str
    understood: str
    sheets: int = 0
    rows: int = 0
    not_found: List[str] = field(default_factory=list)
    question: str = ""
    error: str = ""
    done: str = ""                      # nothing to change, and why (the build or the writer does it)


# --- the copy ----------------------------------------------------------------------------------------

# --- the meeting draft --------------------------------------------------------------------------------------

DRAFT = "draft: "


def read_meeting_draft(path: str) -> List[Sheet]:
    """The criteria tabs of the team's meeting draft, named "draft: <tab>" so they never collide with the
    bank's sheets; each keeps its own tab name (the writer copies its styling from there)."""
    sheets = parse_workbook(path)
    for s in sheets:
        s.tab, s.name = s.name, DRAFT + s.name
    if not sheets:
        raise ValueError("no criteria tab in the draft: a tab needs the header row (Section, Sub Section, "
                         "Criteria, Marks...)")
    return sheets


@dataclass
class TabChoice:
    """Which meeting-draft tab a group of categories takes: proposed by the system, confirmed by the team."""
    group: str
    categories: List[int]
    tab: str
    sure: bool
    why: str
    others: List[str] = field(default_factory=list)     # the next closest tabs


def _name_hits(name: str, text: str) -> List[str]:
    """Words of a tab's name found in the text (or the start of one: "Eng" in "Engineering")."""
    words = [w for w in tokens(name.replace(DRAFT, "")) if "_" not in w and len(w) > 2]
    theirs = [w for w in tokens(text) if "_" not in w and len(w) > 2]
    return [w for w in words if any(t.startswith(w) or w.startswith(t) for t in theirs)]


def propose_tabs(categories: Sequence[Category], tabs: Sequence[Sheet]) -> List[TabChoice]:
    """For each group of the list, the draft tab that fits it best: by the words of the tab's name, then by
    the questions only that tab asks. A choice is sure only when no other tab comes close."""
    groups: Dict[str, List[Category]] = defaultdict(list)
    for c in categories:
        groups[c.group or ""].append(c)
    if len(tabs) == 1:
        return [TabChoice(g, [c.number for c in cs], tabs[0].tab or tabs[0].name, True, "the draft has one tab")
                for g, cs in groups.items()]
    everywhere = set.intersection(*[{normalise(r.criteria) for r in t.rows} for t in tabs])
    texts = {t.name: " ".join([t.tab or t.name] + [r.criteria for r in t.rows if normalise(r.criteria) not in everywhere])
             for t in tabs}
    emb = TfidfEmbedder().fit(list(texts.values()))
    vecs = {n: emb.vector(x) for n, x in texts.items()}
    out = []
    for g, cs in groups.items():
        q = emb.vector(" ".join([g] + [c.description for c in cs]))
        scored = []
        for t in tabs:
            hits = _name_hits(t.tab or t.name, g or " ".join(c.description for c in cs))
            scored.append((cosine(q, vecs[t.name]) + 0.5 * len(hits), hits, t))
        scored.sort(key=lambda x: -x[0])
        best, hits, tab = scored[0]
        second = scored[1][0] if len(scored) > 1 else 0.0
        sure = best >= 0.1 and best - second >= 0.1
        why = (f"its name matches {', '.join(repr(h) for h in hits)}" if hits else
               "its own questions are closest to these categories' words" if best >= 0.05 else
               "no tab's name or questions match this group")
        if not sure and best >= 0.05:
            why += f"; {scored[1][2].tab} is as close"
        out.append(TabChoice(g, [c.number for c in cs], tab.tab or tab.name, sure, why,
                             [x[2].tab or x[2].name for x in scored[1:3]]))
    return out


def from_meeting_draft(job: Job, tabs: Sequence[Sheet], choice: Dict[str, str]) -> (List[Plan], Dict[str, str]):
    """Every category from its group's tab of the meeting draft (`choice`: group -> tab name)."""
    by_tab = {(t.tab or t.name): t for t in tabs}
    plans, sources = [], {}
    for c in job.categories:
        name = choice.get(c.group or "")
        if name not in by_tab:
            raise ValueError(f"no draft tab chosen for the group '{c.group or '(none)'}'" if not name else
                             f"the draft has no tab '{name}'")
        t = by_tab[name]
        target = Target(job.code(c.number), c.description, job.client, c.group,
                        client_name=job.client_name or job.client, sub_categories=list(c.sub_categories))
        plans.append(from_sheet(Match(t, 1.0, 1.0), target))
        sources[target.code] = f"{name} (the meeting draft): the tab for {c.group or 'these categories'}"
    return plans, sources


def draft_tab(tabs: Sequence[Sheet], name: str) -> Optional[Sheet]:
    want = (name or "").replace(DRAFT, "").strip().lower()
    return next((t for t in tabs if (t.tab or t.name).strip().lower() == want), None)


def copy_from_sheet(plans: List[Plan], sources: Dict[str, str], job: Job, sheet: Sheet, label: str, op: dict,
                    comment: Comment, changes: List[Change]) -> int:
    """Copy the chosen categories (or only op["section"] of them) from one given sheet, e.g. a draft tab."""
    n = 0
    by_number = {c.number: c for c in job.categories}
    for i, p in enumerate(plans):
        if p not in _pick(plans, op) or p.skeleton.sheet is sheet:
            continue
        if op.get("section"):
            if _section_from(p, sheet, section_key(op["section"]), label, comment, changes):
                n += 1
            continue
        c = by_number[int(p.target.code[-3:])]
        before = p.skeleton.sheet
        target = Target(p.target.code, c.description, job.client, c.group,
                        client_name=job.client_name or job.client, sub_categories=list(c.sub_categories))
        plans[i] = from_sheet(Match(sheet, 1.0, 1.0), target)
        sources[p.target.code] = label
        changes.append(Change(p.target.code, "source", "", f"{before.tab or before.name} -> {label}", comment.id))
        n += 1
    return n


def _section_from(p: Plan, sheet: Sheet, key: str, label: str, comment: Comment, changes: List[Change]) -> bool:
    """One section of a plan, replaced by the same section of `sheet`, its questions and their marks; the
    section is then one no rebalance moves."""
    theirs = [r for r in sheet.rows if section_key(r.section) == key]
    if not theirs:
        return False
    mine = [i for i, x in enumerate(p.rows) if x.kind == "question" and section_key(x.row.section) == key]
    section = p.rows[mine[0]].row.section if mine else theirs[0].section
    new = [deepcopy(r) for r in theirs]
    insert_rows(p, key, new, NEW, f"{sheet.name} ({sheet.client or 'draft'})", t_reason(comment),
                section_label=section)
    for r, src in zip(new, theirs):                       # insert_rows parks marks for a split: these are given
        r.section = section
        r.marks, r.system, r.compliance, r.option_scores = src.marks, src.system, src.compliance, src.option_scores
    for i in reversed(mine):
        drop_row(p, i, f"section from {sheet.name}: comment {comment.id}")
    p.fixed_sections.add(key)
    changes.append(Change(p.target.code, "source", "", f"section {key} ({len(mine)} questions) -> "
                          f"{len(new)} questions and marks from {label}", comment.id))
    return True


def _copy(job: Job, c: Category, best: Candidate) -> Plan:
    target = Target(job.code(c.number), c.description, job.client, c.group,
                    client_name=job.client_name or job.client, sub_categories=list(c.sub_categories))
    return from_sheet(Match(best.sheet, best.score, best.text), target)


def draft(job: Job, sheets: Sequence[Sheet]) -> (List[Plan], Dict[str, str], Matcher):
    """Every category's plan, copied from its closest past sheet, and the matcher's reason for each."""
    matcher = Matcher(sheets, leave_out=[(job.client, job.round)] if job.leave_out_own_round else [])
    plans, sources = [], {}
    for c in job.categories:
        best: Optional[Candidate] = matcher.best(Want(c.description, c.group, job.client))
        if best is None:
            raise ValueError(f"no past sheet in the bank to start {job.code(c.number)} from")
        plans.append(_copy(job, c, best))
        sources[plans[-1].target.code] = best.why
    return plans, sources, matcher


def resource(plans: List[Plan], sources: Dict[str, str], job: Job, matcher: Matcher, op: dict,
             comment: Comment, changes: List[Change]) -> int:
    """The `source` ability: copy the chosen categories again, from the closest past sheet that fits
    (a country, clients to take from or to avoid); with "section", copy only that section of it, its
    questions and their marks. Returns the number of sheets changed."""
    if op.get("section"):
        return _resource_section(plans, job, matcher, op, comment, changes)
    fits = _fits(op)
    n = 0
    by_number = {c.number: c for c in job.categories}
    for i, p in enumerate(plans):
        if p not in _pick(plans, op):
            continue
        current = p.skeleton.sheet
        if fits(current):
            continue
        c = by_number[int(p.target.code[-3:])]
        best = next(iter(matcher.candidates(Want(c.description, c.group, job.client), 1, only=fits)), None)
        if best is None:
            continue
        plans[i] = _copy(job, c, best)
        sources[p.target.code] = best.why
        changes.append(Change(p.target.code, "source", "", f"{current.code or current.name} -> {best.why}",
                              comment.id))
        n += 1
    return n


def _fits(op: dict):
    country = (op.get("country") or "").upper() or None
    only = {c.upper() for c in op.get("clients") or []}
    avoid = {c.upper() for c in op.get("not_clients") or []}
    return lambda s: (not country or (s.country or "").upper() == country) and \
        (not only or (s.client or "").upper() in only) and (s.client or "").upper() not in avoid


def _resource_section(plans: List[Plan], job: Job, matcher: Matcher, op: dict, comment: Comment,
                      changes: List[Change]) -> int:
    """One section of each chosen sheet, as the closest fitting past sheet has it, marks included; the
    section is then one no rebalance moves."""
    key, fits = section_key(op["section"]), _fits(op)
    by_number = {c.number: c for c in job.categories}
    n = 0
    for p in _pick(plans, op):
        c = by_number[int(p.target.code[-3:])]
        best = next(iter(matcher.candidates(Want(c.description, c.group, job.client), 1, only=fits)), None)
        if best and best.sheet is not p.skeleton.sheet and _section_from(p, best.sheet, key, best.why, comment, changes):
            n += 1
    return n


def t_reason(comment: Comment) -> str:
    return f"comment {comment.id}: {comment.text[:80]}"


def name_the_client(plans: List[Plan], job: Job) -> List[Change]:
    """Another client's name in a copied question becomes this client's."""
    own = (job.client or "").upper()
    names = sorted({a for c, aliases in client_aliases().items() if c.upper() != own for a in aliases},
                   key=len, reverse=True)
    if not names:
        return []
    rx = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(re.escape(n) for n in names) + r")(?![A-Za-z0-9])", re.I)
    out = []
    for p in plans:
        for q in p.questions:
            new = rx.sub(job.client_name or job.client, q.row.criteria)
            if new != q.row.criteria:
                out.append(Change(p.target.code, "named", q.row.criteria, new, "body"))
                q.row.criteria = new
                q.note("another client's name replaced")
    return out


# --- applying ----------------------------------------------------------------------------------------

def _pick(plans: List[Plan], op: dict) -> List[Plan]:
    cats, skip = op.get("categories", "all"), set(op.get("except") or [])
    chosen = plans if cats in ("all", None, []) or isinstance(cats, str) else \
        [p for p in plans if int(p.target.code[-3:]) in set(cats)]
    return [p for p in chosen if int(p.target.code[-3:]) not in skip]


def _value(fld: str, v):
    kind = SETTABLE[fld]
    if kind is bool:
        return v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "1")
    if kind is float:
        return float(v)
    if kind is int:
        return int(v)
    return None if v in (None, "") else str(v)


def _set(row: Row, fields: dict) -> List[str]:
    done = []
    for fld, v in fields.items():
        if fld not in SETTABLE:
            continue
        v = _value(fld, v)
        if fld == "marks":
            if row.system is not None and row.compliance is None:
                row.system = v
            elif row.compliance is not None and row.system is None:
                row.compliance = v
        setattr(row, fld, v)
        done.append(f"{fld}={v}")
    return done


def _new_row(fields: dict, section: str) -> Row:
    r = Row(source_file="<comment>", sheet="", excel_row=0, section=section, criteria=str(fields["criteria"]))
    _set(r, {k: v for k, v in fields.items() if k != "criteria"})
    if r.marks is None:
        r.marks = 0.0
    fix_marks_columns(r)
    return r


def _section_label(plan: Plan, key: str) -> Optional[str]:
    return next((q.row.section for q in plan.questions if section_key(q.row.section) == key), None)


def apply(plans: List[Plan], comment: Comment, t: Translation, index: List[dict],
          changes: List[Change], fixes: Dict[str, str]) -> Landing:
    """Apply one comment's operations across the job. Fixers are collected and run last."""
    land = Landing(comment.id, t.understood, question=t.question)
    ids = {d["id"]: d["key"] for d in index}
    sheets, rows = set(), 0
    for op in t.operations:
        action = op.get("action")
        if action not in ACTIONS:
            land.not_found.append(f"unknown ability '{action}'")
            continue
        if action == "fix":
            if op.get("fix") in FIXES:
                fixes.setdefault(op["fix"], comment.id)
            else:
                land.not_found.append(f"unknown fixer '{op.get('fix')}'")
            continue
        if action == "source":
            continue                                    # copying: resource()
        targets = _pick(plans, op)
        if action == "add":
            fields, key = dict(op.get("fields") or {}), section_key(op.get("section") or "")
            fields.setdefault("criteria", op.get("text") or "")
            if not fields.get("criteria") or not key:
                land.not_found.append("an add without a question or a section")
                continue
            for p in targets:
                if any(normalise(q.row.criteria) == normalise(fields["criteria"]) for q in p.questions):
                    continue                            # already there: applying twice changes nothing
                row = _new_row(fields, _section_label(p, key) or op.get("section"))
                marks = row.marks
                insert_rows(p, key, [row], NEW, f"comment {comment.id}", t.understood or comment.text)
                row.marks = marks                       # insert_rows parks marks at 0 for a split; a comment sets them
                fix_marks_columns(row)
                changes.append(Change(p.target.code, "added", row.criteria, f"in {key}", comment.id))
                sheets.add(p.target.code)
                rows += 1
            continue
        wanted = [ids[q] for q in op.get("questions") or [] if q in ids]
        missing = [q for q in op.get("questions") or [] if q not in ids]
        if missing:
            land.not_found.append(f"no question {', '.join(missing)} in the draft")
        if action == "limit":
            key, n = section_key(op.get("section") or ""), op.get("n")
            if not key or not isinstance(n, int) or n < 0:
                land.not_found.append("a limit without a section or a number")
                continue
            for p in targets:
                rows = [i for i, x in enumerate(p.rows) if x.kind == "question" and section_key(x.row.section) == key]
                if len(rows) <= n:
                    continue
                rank = lambda i: (wanted.index(normalise(p.rows[i].row.criteria))
                                  if normalise(p.rows[i].row.criteria) in wanted else len(wanted), i)
                drop = sorted(sorted(rows, key=rank)[n:], reverse=True)
                for i in drop:
                    before = p.rows[i].row.criteria
                    drop_row(p, i, f"limit {n} in {key}: comment {comment.id}")
                    changes.append(Change(p.target.code, "removed", before, f"at most {n} in {key}", comment.id))
            continue
        if not wanted:
            continue
        for p in targets:
            hit = [i for i, x in enumerate(p.rows) if x.kind == "question" and normalise(x.row.criteria) in wanted]
            for i in reversed(hit):
                q = p.rows[i]
                before = q.row.criteria
                if action == "remove":
                    drop_row(p, i, f"comment {comment.id}")
                    changes.append(Change(p.target.code, "removed", before, "", comment.id))
                elif action == "reword":
                    if not op.get("text"):
                        continue
                    q.row.criteria = op["text"]
                    q.note(f"reworded: comment {comment.id}")
                    changes.append(Change(p.target.code, "reworded", before, op["text"], comment.id))
                elif action == "set":
                    done = _set(q.row, op.get("fields") or {})
                    if not done:
                        continue
                    if "marks" in (op.get("fields") or {}):
                        p.fixed_sections.add(section_key(q.row.section))
                    q.note(f"set {', '.join(done)}: comment {comment.id}")
                    changes.append(Change(p.target.code, "set", before, ", ".join(done), comment.id))
                elif action == "limit":
                    continue                            # applied per sheet, below
                elif action == "move":
                    key = section_key(op.get("section") or "")
                    if not key or key == section_key(q.row.section):
                        continue
                    row = deepcopy(q.row)
                    drop_row(p, i, f"moved: comment {comment.id}")
                    row.section = _section_label(p, key) or op.get("section")
                    marks = row.marks
                    insert_rows(p, key, [row], NEW, f"comment {comment.id}", t.understood or comment.text)
                    row.marks = marks
                    fix_marks_columns(row)
                    changes.append(Change(p.target.code, "moved", before, f"to {key}", comment.id))
                else:
                    continue
                sheets.add(p.target.code)
                rows += 1
    land.sheets, land.rows = len(sheets), rows
    return land


def past_names(sheets: Sequence[Sheet]) -> Dict[str, tuple]:
    """Question wording -> the (short name, acronym) past work gave it most often, approved work first."""
    seen: Dict[str, Counter] = defaultdict(Counter)
    for s in sheets:
        weight = 3 if s.standing == "approved" else 1 if s.standing != "generated" else 0
        for r in s.rows:
            if r.archive_short_name and weight:
                seen[normalise(r.criteria)][(r.archive_short_name, r.acronym or "")] += weight
    return {k: c.most_common(1)[0][0] for k, c in seen.items()}


def run_fixes(plans: List[Plan], fixes: Dict[str, str], changes: List[Change],
              names: Optional[Dict[str, tuple]] = None):
    """The template fixers the comments asked for, over every question, after every other change."""
    from ..validate import needs_names
    for p in plans:
        for q in p.questions:
            r, before = q.row, q.row.criteria
            for name, cid in fixes.items():
                what = None
                if name == "marks_columns" and fix_marks_columns(r):
                    what = "marks repeated in System or Compliance"
                elif name == "upload_flags":
                    what = fix_upload_flags(r)
                elif name == "option_scores":
                    what = fix_option_scores(r)
                elif name == "eligibility_flag":
                    want = section_key(r.section) == "eligibility"
                    if bool(r.eligibility) != want:
                        r.eligibility, what = want, f"Eligibility {'TRUE' if want else 'cleared'}"
                elif name == "acronyms" and r.archive_short_name and not r.acronym:
                    r.acronym = acronym_for(r.archive_short_name)
                    what = f"acronym {r.acronym}"
                elif name == "short_names" and needs_names(r) and not r.archive_short_name and names:
                    found = names.get(normalise(r.criteria))
                    if found:
                        r.archive_short_name = found[0]
                        r.acronym = r.acronym or found[1] or acronym_for(found[0])
                        what = f"short name {r.archive_short_name} ({r.acronym}), from past work"
                if what:
                    changes.append(Change(p.target.code, "fixed", before, what, cid))
        if "short_names" in fixes or "acronyms" in fixes:
            _number_repeats(p, changes, fixes.get("short_names") or fixes["acronyms"])


def _number_repeats(p: Plan, changes: List[Change], cid: str):
    """Acronyms are unique in a sheet: a repeated short name (a second shareholder's ID) is numbered."""
    seen: Counter = Counter()
    for q in p.questions:
        r = q.row
        if not r.acronym:
            continue
        seen[r.acronym] += 1
        if seen[r.acronym] > 1:
            n = seen[r.acronym]
            r.archive_short_name, old = f"{r.archive_short_name or r.acronym} {n}", r.acronym
            r.acronym = f"{old} {n}"
            changes.append(Change(p.target.code, "fixed", r.criteria, f"acronym {old} repeated: now {r.acronym}", cid))


def settle_marks(plans: List[Plan], changes: List[Change]) -> List[str]:
    """A sheet no longer at 100 is rebalanced over the sections no comment set."""
    notes = []
    for p in plans:
        if abs(p.total() - TOTAL_MARKS) < 1e-6:
            continue
        before = p.total()
        try:
            note = rebalance_others(p, p.fixed_sections, "the comments' changes") if p.fixed_sections \
                else rebalance_to_100(p, "the comments' changes")
        except MarksError as e:
            note = str(e)
        if abs(p.total() - TOTAL_MARKS) > 1e-6:
            notes.append(f"{p.target.code}: marks total {p.total():g} after the comments, not {TOTAL_MARKS}")
        changes.append(Change(p.target.code, "marks", "", f"{before:g} -> {p.total():g}" +
                              (f": {note}" if note else ""), "body"))
    return notes
