"""The agent (spec 22 D): a conversation with the team about one job's draft criteria workbook.

The draft's first version comes from the team's meeting draft (the criteria drafted with the client), each
category taking its group's tab; without one, every category is copied from the closest past sheet in the
bank (the matcher says why). Then the team writes, and the agent works: it looks at the draft and at past
work with its tools, changes the draft, checks it, and replies with what it changed and where - or asks
one question when it needs something it cannot find. Each message that changes the draft makes a new
version; undo steps back one.

Nothing about any client is written here. The agent's instructions describe the upload platform's
template and the tools; what a client wants comes only from the team's messages, which are kept as
comments (their words, who, the job) so later jobs can be offered them.

The tools (all general):
  overview   the categories, where each sheet was copied from, marks and findings
  find       the draft's questions matching words, a section or categories, and where they are
  read       one sheet, row by row
  past       how past work in the bank asked something (wording, clients, marks)
  sources    the past sheets closest to a category, each with why
  edit       remove, reword, add, set fields, move, limit questions; run a template fixer
  copy       copy categories (or one section of them) again from a tab of the meeting draft or from another
             past sheet
  check      the platform's and the template's findings, and sheets not at 100
  remembered what the team asked before and kept: for every client, for this client, from earlier jobs -
             offered, never applied unless the team says so
  web        the internet, when past work has no answer (a requirement, licence or standard no past client
             asked for); the answer comes with its sources, and every request is anonymised first
"""

import json
import os
import time
import uuid
from collections import Counter
from dataclasses import asdict
from typing import Callable, Dict, List, Optional, Sequence

from ..parser import Sheet, normalise, section_key
from ..plan import Plan, plan_from_dict, plan_to_dict, to_sheet
from ..schema import TOTAL_MARKS
from ..validate import check_template, validate_sheet
from .build import (DRAFT, FIXES, Category, Change, Job, apply, copy_from_sheet, draft,
                    from_meeting_draft, name_the_client, past_names, resource, run_fixes, settle_marks)
from .build import draft_tab as find_tab          # "draft_tab" is also copy's argument
from .comments import Comment
from .matcher import Matcher, Want

MAX_STEPS = 24
RESULT_CHARS = 3000

SYSTEM = """You work with a procurement team that prepares supplier-prequalification criteria for clients
on an online tender platform. One job is one client's workbook: a sheet per category of the client's
approved category list. Each sheet started from the team's meeting draft (criteria the team drafted with
the client, one tab per group of categories) or, without one, from the closest past sheet in the bank (the
approved work of past clients); the team then tells you what to change, in a conversation.

A sheet is a list of questions in sections (declaration, company information, eligibility, registration
and statutory, shareholders, integrity, sustainability, technical, service level, human resources,
experience, trade references, financial, submission), each section closing with a subtotal. A question
row has: Section, Sub Section, Criteria (the question), Marks, and the same marks in System (scored by
the platform) or Compliance (scored by an evaluator); Eligibility (a pass/fail document); Archive Short
Name and Acronym (for an uploaded document); Answer Type (1 text, 2 single select, 3 multi select,
4 yes/no, 5 attachment); Mandatory; Attachment and Compliance (upload flags); Options and Options Scores
(comma lists for types 2 and 3, the best option scoring the row's marks); Gate Question (on the
organization-type question that decides which questions each business type answers); Applies To (the
business types a question is for); Verify Against. Every sheet's marks total 100.

How you work:
- Do what the team asks, in full, everywhere it reaches. Look before you change: find the questions
  (their wording can differ from the team's words), read a sheet, see how past work asked something.
- Answer from the bank first: how past approved work asked it (past, sources). Only when past work has
  no answer (a requirement, licence, standard or document no past client asked for) search the internet
  with web, and say in your reply what came from the web and from which source.
- A broad request (review, improve, make consistent, advise, remove repetition) is yours to decide:
  make the changes you judge right and give your reason for each.
- When you add a question and a sheet already asks for the same thing, reword that one instead.
- Keep what the team did not ask to change. Never invent requirements.
- Marks: after your changes the tools bring each sheet back to 100 over the sections nobody set; a
  section whose marks you set is kept.
- Ask one short question, and change nothing, only when you need content you cannot find (a screenshot,
  an attachment, text that is cut off) or when the request could mean two changes with different results.
- When done, reply in plain words: what you changed and where (how many sheets, which), and anything you
  could not do. If check found problems you did not fix, name them at the end, so the team can ask. The team can undo your whole reply with one click, so do not ask for permission.

Each answer is one step, as JSON: {"tool": "<a tool name, or empty when you reply>", "args": "<the tool's
arguments as a JSON object, in a string>", "reply": "<your reply to the team, when tool is empty>"}.

Tools (arguments):
- overview {}: every category, where its sheet was copied from, its questions, total and findings.
- find {"text": words, "section": a section, "categories": [numbers]}: the draft's questions that match,
  each with its exact wording and the categories that have it. All arguments optional.
- read {"category": number}: one sheet, row by row.
- past {"text": words, "section": a section, "client": a client}: how past work in the bank asked it.
- sources {"category": number, "clients": [...], "country": code}: the past sheets closest to it.
- edit {"action": "remove" | "reword" | "add" | "set" | "move" | "limit" | "fix", "categories": "all" or
  [numbers], "except": [numbers], "questions": [exact wordings, from find or read], "text": the new
  wording (reword), "section": a section (add, move, limit), "fields": {criteria, sub_section, marks,
  answer_type, options, option_scores, mandatory, attachment, compliance_attach, eligibility,
  archive_short_name, acronym, gate_question, applies_to, verify_against} (add, set), "n": how many to keep
  (limit: the questions listed are kept first), "fix": one of """ + ", ".join(FIXES) + """, "why": your
  reason}.
- copy {"categories": [numbers] or "all", "draft_tab": a tab of the meeting draft, or "clients": [...],
  "country": code, "not_clients": [...] to take the closest past sheet; "section": a section (only that
  section, with its marks), "why": your reason}.
- check {"category": number (optional)}: the findings to fix.
- web {"question": a question in words}: search the internet when past work has no answer; returns an
  answer and its sources.
- remembered {"text": words (optional)}: what the team asked before and kept (for every client, or for
  this client in earlier jobs), each with where it came from. Apply one only when the team asks you to."""

WEB_SYSTEM = """You answer a procurement team's question from the web: what suppliers are asked for in a
country or sector (licences, registrations, standards, certificates, documents). Answer in a few sentences,
specifically, saying what each source says. Never invent: say so when you found nothing."""
WEB_SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}


def web_search(llm, client: str) -> Optional[Callable[[str], tuple]]:
    """The web tool's search, through the model (anonymised like every request); None when the model
    cannot search."""
    if not hasattr(llm, "last_sources"):
        return None

    def ask(question: str):
        data = llm.complete_json(WEB_SYSTEM, question, WEB_SCHEMA, "agent_web", client=client, search=True)
        return data.get("answer", ""), list(getattr(llm, "last_sources", []) or [])
    return ask


SCHEMA = {"type": "object",
          "properties": {"tool": {"type": "string"}, "args": {"type": "string"}, "reply": {"type": "string"}},
          "required": ["tool", "args", "reply"]}


# --- the job's state on disk --------------------------------------------------------------------------

class Session:
    """A job's draft and conversation, kept in `<folder>/<name>/`: state.json (the job, the current
    version), versions/vNNNN.json (what each version holds), conversation.jsonl. The criteria's is
    "agent"; the category list's is "list-agent" (brain/list_agent.py)."""

    def __init__(self, folder: str, name: str = "agent"):
        self.dir = os.path.join(folder, name)
        self.state_path = os.path.join(self.dir, "state.json")
        self.log_path = os.path.join(self.dir, "conversation.jsonl")

    @property
    def started(self) -> bool:
        return os.path.exists(self.state_path)

    def state(self) -> dict:
        with open(self.state_path) as fh:
            return json.load(fh)

    def _save_state(self, st: dict):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(st, fh, indent=1)
        os.replace(tmp, self.state_path)

    def job(self) -> Job:
        d = self.state()["job"]
        return Job(**{**d, "categories": [Category(**c) for c in d["categories"]]})

    def start(self, job: Job, plans: List[Plan], sources: Dict[str, str], note: str):
        """A first version; starting again adds a version (the earlier ones stay, so it can be undone)."""
        return self.start_with(asdict(job), {"sources": sources, "plans": [plan_to_dict(p) for p in plans]}, note)

    def start_with(self, job: dict, payload: dict, note: str) -> int:
        os.makedirs(os.path.join(self.dir, "versions"), exist_ok=True)
        old = self.state()["versions"] if self.started else []
        self._save_state({"job": job, "version": 0, "versions": old})
        v = self.save_payload(payload)
        self.add({"role": "system", "text": note, "version": v})
        return v

    def save_version(self, plans: List[Plan], sources: Dict[str, str]) -> int:
        return self.save_payload({"sources": sources, "plans": [plan_to_dict(p) for p in plans]})

    def save_payload(self, payload: dict) -> int:
        st = self.state()
        v = max(st["versions"], default=0) + 1
        with open(os.path.join(self.dir, "versions", f"v{v:04d}.json"), "w") as fh:
            json.dump(payload, fh)
        if st["version"]:                               # the version it was made from: what undo goes back to
            st.setdefault("parents", {})[str(v)] = st["version"]
        st["versions"].append(v)
        st["version"] = v
        self._save_state(st)
        return v

    def load_payload(self, version: Optional[int] = None) -> dict:
        v = version or self.state()["version"]
        with open(os.path.join(self.dir, "versions", f"v{v:04d}.json")) as fh:
            return json.load(fh)

    def load(self, sheets: Dict[str, Sheet], version: Optional[int] = None):
        d = self.load_payload(version)
        return [plan_from_dict(p, sheets) for p in d["plans"]], dict(d["sources"])

    def undo(self) -> Optional[int]:
        """Back to the version the current one was made from (after an undo, that is not simply the one with
        the number before it); None when there is none."""
        st = self.state()
        back = st.get("parents", {}).get(str(st["version"]))
        if back is None:                                # versions saved before parents were kept
            older = [v for v in st["versions"] if v < st["version"]]
            back = older[-1] if older else None
        if back is None:
            return None
        st["version"] = back
        self._save_state(st)
        self.add({"role": "system", "text": f"Undone: back to version {back}.", "version": back})
        return back

    def add(self, message: dict) -> dict:
        message = {"id": uuid.uuid4().hex[:10], "at": time.strftime("%Y-%m-%d %H:%M:%S"), **message}
        os.makedirs(self.dir, exist_ok=True)
        with open(self.log_path, "a") as fh:
            fh.write(json.dumps(message, ensure_ascii=False) + "\n")
        return message

    def messages(self) -> List[dict]:
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path) as fh:
            return [json.loads(line) for line in fh if line.strip()]


# --- the tools -------------------------------------------------------------------------------------------

def _number(p: Plan) -> int:
    return int(p.target.code[-3:])


def _ranges(numbers: Sequence[int]) -> str:
    ns, out, i = sorted(set(numbers)), [], 0
    while i < len(ns):
        j = i
        while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
            j += 1
        out.append(f"{ns[i]}" if i == j else f"{ns[i]}-{ns[j]}")
        i = j + 1
    return ", ".join(out)


def _pick(plans: List[Plan], cats, skip=()) -> List[Plan]:
    if cats in (None, "", "all", []) or isinstance(cats, str):
        chosen = plans
    else:
        wanted = {int(c) for c in cats}
        chosen = [p for p in plans if _number(p) in wanted]
    return [p for p in chosen if _number(p) not in {int(c) for c in skip or []}]


def _words(text: str) -> List[str]:
    return [w for w in normalise(text or "").split() if len(w) > 2]


def _match(words: List[str], wording: str) -> float:
    if not words:
        return 1.0
    have = set(normalise(wording).split())
    return sum(1 for w in words if w in have or any(h.startswith(w) for h in have)) / len(words)


def _row_line(r) -> str:
    bits = [f"marks {r.marks:g}" if r.marks is not None else ""]
    if r.system is not None:
        bits.append(f"system {r.system:g}")
    if r.compliance is not None:
        bits.append(f"compliance {r.compliance:g}")
    for name in ("answer_type", "options", "option_scores", "archive_short_name", "acronym", "applies_to",
                 "verify_against"):
        v = getattr(r, name)
        if v not in (None, ""):
            bits.append(f"{name} {v}")
    for flag in ("mandatory", "attachment", "compliance_attach", "eligibility", "gate_question"):
        if getattr(r, flag):
            bits.append(flag)
    return " | ".join(b for b in bits if b)


class Tools:
    def __init__(self, job: Job, plans: List[Plan], sources: Dict[str, str], sheets: Sequence[Sheet],
                 matcher: Matcher, message: Comment, changes: List[Change], remembered: Sequence[Comment] = (),
                 web: Optional[Callable[[str], tuple]] = None):
        self.job, self.plans, self.sources = job, plans, sources
        self.drafts = [s for s in sheets if s.name.startswith(DRAFT)]          # the meeting draft's tabs
        self.sheets = [s for s in sheets if not s.name.startswith(DRAFT)]      # the bank's
        self.matcher, self.message, self.changes, self.remembered = matcher, message, changes, list(remembered)
        self.web = web

    def run(self, name: str, args: dict) -> str:
        fn = getattr(self, f"tool_{name}", None)
        if fn is None:
            return f"error: no tool '{name}'; use one of overview, find, read, past, sources, edit, copy, check, " \
                   f"remembered, web"
        try:
            return fn(**args)
        except TypeError as e:
            return f"error: wrong arguments for {name} ({e})"
        except (ValueError, KeyError) as e:
            return f"error: {e}"

    def tool_overview(self) -> str:
        cats = {c.number: c for c in self.job.categories}
        lines = [f"The meeting draft's tabs: {', '.join(t.tab or t.name for t in self.drafts)}"] if self.drafts else []
        for p in self.plans:
            c = cats.get(_number(p))
            src = self.sources.get(p.target.code, "").split(":")[0]
            n = len(validate_sheet(to_sheet(p)))
            lines.append(f"{_number(p)} | {p.target.description} | {p.target.group or '-'} | from {src} | "
                         f"{len(p.questions)} questions, total {p.total():g}" + (f", {n} findings" if n else "") +
                         (" | individual consultants may apply" if c and c.individual else "") +
                         (f" | sub-categories: {'; '.join(c.sub_categories)}" if c and c.sub_categories else ""))
        return "\n".join(lines)

    def tool_find(self, text: str = "", section: str = "", categories=None) -> str:
        key, words = section_key(section) if section else None, _words(text)
        seen: Dict[str, dict] = {}
        for p in _pick(self.plans, categories):
            for q in p.questions:
                if key and section_key(q.row.section) != key:
                    continue
                score = _match(words, q.row.criteria)
                if score < 0.5:
                    continue
                d = seen.setdefault(normalise(q.row.criteria), {"text": q.row.criteria, "score": score,
                                                                 "section": section_key(q.row.section),
                                                                 "numbers": [], "row": q.row})
                d["numbers"].append(_number(p))
        found = sorted(seen.values(), key=lambda d: (-d["score"], -len(d["numbers"])))[:40]
        if not found:
            return "nothing in the draft matches"
        n = len(self.plans)
        return "\n".join(f'"{d["text"]}" [{d["section"]}] in {"all " + str(n) if len(d["numbers"]) == n else _ranges(d["numbers"])}'
                         f" | {_row_line(d['row'])}" for d in found)

    def tool_read(self, category) -> str:
        p = next((p for p in self.plans if _number(p) == int(category)), None)
        if p is None:
            return f"no category {category}"
        out = [f"{p.target.code}: {p.target.description} (group {p.target.group or '-'}; copied from "
               f"{self.sources.get(p.target.code, '?')}; total {p.total():g})"]
        for x in p.rows:
            if x.kind == "question":
                r = x.row
                out.append(f"[{section_key(r.section)}] {r.sub_section or ''} | {r.criteria} | {_row_line(r)}")
            else:
                out.append("--- subtotal" if x.kind == "subtotal" else "--- total")
        return "\n".join(out)

    def tool_past(self, text: str = "", section: str = "", client: str = "") -> str:
        key, words = section_key(section) if section else None, _words(text)
        seen: Dict[str, dict] = {}
        for s in self.sheets:
            if client and (s.client or "").upper() != client.upper():
                continue
            for r in s.rows:
                if key and section_key(r.section) != key:
                    continue
                score = _match(words, r.criteria)
                if score < 0.6:
                    continue
                d = seen.setdefault(normalise(r.criteria), {"text": r.criteria, "score": score, "clients": Counter(),
                                                             "marks": Counter(), "row": r,
                                                             "section": section_key(r.section)})
                d["clients"][f"{s.client or '?'} {s.standing or ''}".strip()] += 1
                d["marks"][r.marks or 0] += 1
        found = sorted(seen.values(), key=lambda d: (-d["score"], -sum(d["clients"].values())))[:20]
        if not found:
            return "no past question matches"
        return "\n".join(f'"{d["text"]}" [{d["section"]}] used by {", ".join(f"{c} ({n} sheets)" for c, n in d["clients"].most_common(4))}'
                         f" | usual marks {d['marks'].most_common(1)[0][0]:g} | {_row_line(d['row'])}" for d in found)

    def tool_sources(self, category, clients=None, country: str = "") -> str:
        c = next((c for c in self.job.categories if c.number == int(category)), None)
        if c is None:
            return f"no category {category}"
        only = {x.upper() for x in clients or []}
        fits = lambda s: (not only or (s.client or "").upper() in only) and \
            (not country or (s.country or "").upper() == country.upper())
        found = self.matcher.candidates(Want(c.description, c.group, self.job.client), 5, only=fits)
        return "\n".join(f"{x.sheet.name}: {x.why}" for x in found) or "no past sheet fits"

    def tool_edit(self, action: str, categories="all", questions=None, text: str = "", section: str = "",
                  fields: Optional[dict] = None, n: Optional[int] = None, fix: str = "", why: str = "",
                  **_except) -> str:
        op = {"action": action, "categories": categories, "except": _except.get("except") or [],
              "questions": list(questions or []), "text": text, "section": section, "fields": fields or {},
              "n": n, "fix": fix, "why": why}
        if action == "fix":
            if fix not in FIXES:
                return f"error: no fixer '{fix}'; use one of {', '.join(FIXES)}"
            before = len(self.changes)
            run_fixes(_pick(self.plans, categories, op["except"]), {fix: self.message.id}, self.changes,
                      past_names(self.sheets) if fix == "short_names" else None)
            return self._report(before, why)
        present = {normalise(q.row.criteria) for p in self.plans for q in p.questions}
        missing = [q for q in op["questions"] if normalise(q) not in present]
        index = [{"id": q, "key": normalise(q)} for q in op["questions"]]
        before = len(self.changes)
        land = apply(self.plans, self.message, _Ops(op), index, self.changes, {})
        out = self._report(before, why)
        if missing:
            out += "\nnot in the draft (use the exact wording from find or read): " + "; ".join(missing)
        if land.not_found:
            out += "\n" + "; ".join(land.not_found)
        return out

    def tool_copy(self, categories="all", clients=None, country: str = "", not_clients=None, section: str = "",
                  why: str = "", draft_tab: str = "", **_except) -> str:
        op = {"action": "source", "categories": categories, "except": _except.get("except") or [],
              "clients": clients or [], "country": country, "not_clients": not_clients or [], "section": section}
        before = len(self.changes)
        if draft_tab:
            tab = find_tab(self.drafts, draft_tab)
            if tab is None:
                return f"error: the meeting draft has no tab '{draft_tab}'; its tabs: " + \
                    ", ".join(t.tab or t.name for t in self.drafts)
            copy_from_sheet(self.plans, self.sources, self.job, tab,
                            f"{tab.tab} (the meeting draft)", op, self.message, self.changes)
        else:
            resource(self.plans, self.sources, self.job, self.matcher, op, self.message, self.changes)
        moved = {c.sheet for c in self.changes[before:]}
        name_the_client([p for p in self.plans if p.target.code in moved], self.job)
        return self._report(before, why) if moved else "nothing copied: every chosen sheet already comes from such a " \
                                                       "source, or none fits"

    def tool_check(self, category=None) -> str:
        rules, where, off = Counter(), {}, []
        for p in _pick(self.plans, [category] if category else None):
            if abs(p.total() - TOTAL_MARKS) > 1e-6:
                off.append(f"{_number(p)} ({p.total():g})")
            s = to_sheet(p)
            for f in validate_sheet(s) + check_template(s):
                rules[(f.rule, f.message[:90])] += 1
                where.setdefault((f.rule, f.message[:90]), _number(p))
        lines = [f"{n} x {rule}: {msg} (e.g. category {where[(rule, msg)]})" for (rule, msg), n in rules.most_common(15)]
        if off:
            lines.insert(0, "not at 100: " + ", ".join(off))
        return "\n".join(lines) or "no findings"

    def tool_remembered(self, text: str = "") -> str:
        words = _words(text)
        found = [c for c in self.remembered if _match(words, c.text) >= 0.5]
        if not found:
            return "nothing kept" + (" matches" if words else "")
        return "\n".join(f"- ({c.client or 'every client'}; {c.origin or 'kept'}{'; ' + c.note if c.note else ''}) "
                         f"{c.text}" for c in found[:40])

    def tool_web(self, question: str) -> str:
        if self.web is None:
            return "error: web search is not available with this model"
        answer, sources = self.web(question)
        cited = "; ".join(f"{x.get('title') or x.get('uri')} ({x.get('uri')})" for x in sources[:6])
        return (answer or "nothing found") + (f"\nsources: {cited}" if cited else "\nsources: none given")

    def _report(self, before: int, why: str) -> str:
        new = self.changes[before:]
        for c in new:
            c.why = c.why or why
        if not new:
            return "nothing changed"
        sheets = sorted({c.sheet for c in new if c.sheet})
        kinds = Counter(c.what for c in new)
        return (f"{len(new)} changes ({', '.join(f'{k} {v}' for k, v in kinds.items())}) in {len(sheets)} sheets: "
                f"{_ranges(int(s[-3:]) for s in sheets)}")


class _Ops:
    """One operation, in the shape build.apply reads."""

    def __init__(self, op: dict):
        self.understood, self.operations, self.question = op.get("why") or "", [op], ""


# --- a turn ----------------------------------------------------------------------------------------------

def _history(messages: List[dict], limit: int = 14) -> str:
    out = []
    for m in messages[-limit:]:
        who = {"team": f"team ({m.get('author') or 'team'})", "agent": "you", "system": "note"}[m["role"]]
        out.append(f"{who}: {m['text']}")
    return "\n".join(out)


def _steps(steps: List[dict]) -> str:
    done = []
    for i, s in enumerate(steps, 1):
        result = s["result"] if i > len(steps) - 8 else s["result"][:300] + " ..."
        done.append(f"{i}. {s['tool']} {s['args']}\n-> {result}")
    return "\n".join(done) if done else "(none yet)"


def _prompt(job: Job, overview: str, history: str, message: str, steps: List[dict], brief: str = "") -> str:
    return (f"THE JOB: {job.client}'s criteria workbook, {len(job.categories)} sheets"
            f"{', round ' + job.round if job.round else ''}.\n\n" +
            (f"THE CLIENT'S BRIEF (read it first):\n{brief}\n\n" if brief.strip() else "") +
            f"THE SHEETS:\n{overview}\n\n"
            f"THE CONVERSATION SO FAR:\n{history or '(none)'}\n\nTHE TEAM'S NEW MESSAGE:\n{message}\n\n"
            f"YOUR STEPS FOR THIS MESSAGE:\n{_steps(steps)}\n\nYour next step, as JSON.")


STEP_TIMEOUT = 120         # seconds one step may wait for the model in a conversation


def _ask(llm, system: str, prompt: str, client: str, progress: Callable[[str], None]) -> dict:
    """One step's answer; a request that times out (or loses its connection) is sent once more."""
    if getattr(llm, "timeout", None) is None and hasattr(llm, "timeout"):
        llm.timeout = STEP_TIMEOUT
    try:
        return llm.complete_json(system, prompt, SCHEMA, "agent_step", client=client)
    except Exception as e:
        if not str(e).startswith("network:"):
            raise
        progress(f"the model did not answer ({e}); asking once more")
        return llm.complete_json(system, prompt, SCHEMA, "agent_step", client=client)


def loop(session: Session, llm, system: str, prompt: Callable[[List[dict]], str], run: Callable[[str, dict], str],
         client: str, asked: dict, progress: Callable[[str], None] = lambda m: None,
         max_steps: int = MAX_STEPS) -> tuple:
    """The model's steps for one message: a tool and its arguments each time, the result fed back, until
    it replies. Returns (reply, steps). A model that fails leaves a note in the conversation and raises."""
    steps, reply = [], ""
    for _ in range(max_steps):
        try:
            answer = _ask(llm, system, prompt(steps), client, progress)
        except Exception as e:                          # nothing is saved: the draft stays at its version
            session.add({"role": "system", "text": f"The AI could not answer this message ({e}); the draft is "
                         "unchanged. Send it again when the model works.", "version": session.state()["version"],
                         "answers": asked["id"], "error": True})
            raise
        tool = (answer.get("tool") or "").strip()
        if not tool:
            reply = (answer.get("reply") or "").strip()
            break
        try:
            args = json.loads(answer.get("args") or "{}")
            if not isinstance(args, dict):
                raise ValueError("the arguments are not a JSON object")
            result = run(tool, args)
        except ValueError as e:
            args, result = answer.get("args"), f"error: the arguments are not JSON ({e})"
        steps.append({"tool": tool, "args": json.dumps(args, ensure_ascii=False)[:600], "result": result[:RESULT_CHARS]})
        progress(f"{tool}: {result.splitlines()[0][:120] if result else ''}")
    else:
        reply = _last_word(llm, system, prompt(steps), client, progress)
    return reply, steps


OUT_OF_STEPS = "I stopped at the step limit before finishing; what I changed so far is in this version."


def _last_word(llm, system: str, prompt: str, client: str, progress: Callable[[str], None]) -> str:
    """The reply when the steps ran out: what was done and what was not, so the team can ask for the rest."""
    try:
        answer = _ask(llm, system, prompt + "\n\nYOU HAVE NO STEPS LEFT. Reply now, with an empty tool: what you "
                      "changed, and what you did not get to, so the team can ask for it.", client, progress)
    except Exception:
        return OUT_OF_STEPS
    text = (answer.get("reply") or "").strip()
    return f"{text}\n\n({OUT_OF_STEPS})" if text else OUT_OF_STEPS


def turn(session: Session, sheets: Sequence[Sheet], llm, text: str, author: str = "",
         progress: Callable[[str], None] = lambda m: None, max_steps: int = MAX_STEPS,
         remembered: Sequence[Comment] = (), web: Optional[Callable[[str], tuple]] = None,
         brief: str = "") -> dict:
    """One message from the team: the agent's steps, the changes, the reply. A new version is saved when
    the draft changed. The message itself is logged here; the caller keeps it as a comment too."""
    job = session.job()
    by_name = {s.name: s for s in sheets}
    plans, sources = session.load(by_name)
    history = _history(session.messages())
    asked = session.add({"role": "team", "text": text, "author": author, "version": session.state()["version"]})
    message = Comment(text, said_by=author or "team", client=job.client, job=job.id, kind="specific",
                      about="criteria", id=asked["id"], origin="conversation")
    changes: List[Change] = []
    bank = [x for x in sheets if not x.name.startswith(DRAFT)]
    matcher = Matcher(bank, leave_out=[(job.client, job.round)] if job.leave_out_own_round else [])
    tools = Tools(job, plans, sources, sheets, matcher, message, changes, remembered,
                  web if web is not None else web_search(llm, job.client))
    reply, steps = loop(session, llm, SYSTEM,
                        lambda done: _prompt(job, tools.tool_overview(), history, text, done, brief),
                        tools.run, job.client, asked, progress, max_steps)
    notes = settle_marks(plans, changes) if changes else []
    version = session.save_version(plans, sources) if changes else session.state()["version"]
    said = session.add({"role": "agent", "text": reply or "(no reply)", "version": version,
                        "changes": [asdict(c) for c in changes], "steps": steps, "notes": notes,
                        "answers": asked["id"]})
    return {"reply": said["text"], "version": version, "changes": len(changes),
            "sheets": len({c.sheet for c in changes if c.sheet}), "steps": len(steps), "message": asked["id"],
            "notes": notes}


def start(session: Session, job: Job, sheets: Sequence[Sheet], remembered: Sequence[Comment] = (),
          tabs: Sequence[Sheet] = (), choice: Optional[Dict[str, str]] = None) -> int:
    """The first version: from the meeting draft (`tabs`, each group taking the tab `choice` names), or,
    without one, every category copied from its closest past sheet in the bank."""
    if tabs:
        plans, sources = from_meeting_draft(job, tabs, choice or {})
        name_the_client(plans, job)
        used = Counter(p.skeleton.sheet.tab for p in plans)
        note = (f"Draft started from the meeting draft {os.path.basename(job.draft or '')}: {len(plans)} sheets "
                f"({'; '.join(f'{t} for {n}' for t, n in used.most_common())}).")
    else:
        plans, sources, _ = draft(job, sheets)
        name_the_client(plans, job)
        by_client = Counter(p.skeleton.sheet.client or "?" for p in plans)
        note = (f"Draft started: {len(plans)} sheets, each copied from the closest past sheet in the bank "
                f"({', '.join(f'{c} {n}' for c, n in by_client.most_common())}).")
    if remembered:
        every = sum(1 for c in remembered if not c.client)
        note += (f" Kept from earlier work: {every} for every client and {len(remembered) - every} for "
                 f"{job.client}; ask me to apply any of them.")
    return session.start(job, plans, sources, note)
