"""The job's conversation with the agent (spec 22 D): start the draft (from the team's meeting draft, or
from past work), send a message, undo, look at a sheet, write the workbook. The state lives in the exercise's folder (`agent/`); every team message is also
kept as a comment, so later jobs can be offered it."""

import os
import re
import threading
from dataclasses import asdict
from typing import Dict, List, Optional

from ..brain import agent as ag
from ..brain import build as bd
from ..brain import list_agent as la
from ..brain.comments import CommentStore
from ..check import check_workbook
from ..parser import section_key
from ..plan import to_sheet
from ..store import BankStore
from ..validate import check_template, validate_sheet
from ..writer import Writer
from .common import FlowError, Model, log

_LOCKS: Dict[str, threading.Lock] = {}
_SHEETS: Dict[str, tuple] = {}


def _bank(bank: Optional[str]) -> BankStore:
    from ..paths import current
    path = bank or current().bank
    if not os.path.exists(path):
        raise FlowError(f"no bank at {path}")
    return BankStore(path)


def _sheets(store: BankStore):
    """The bank's sheets, read once per change of the bank file (a turn reads them; reading takes seconds)."""
    stamp = os.stat(store.path).st_mtime_ns
    hit = _SHEETS.get(store.path)
    if not hit or hit[0] != stamp:
        hit = (stamp, store.load_sheets())
        _SHEETS[store.path] = hit
    return hit[1]


_DRAFTS: Dict[str, tuple] = {}


def _meeting_draft(folder: str, rel: str):
    """The meeting draft's criteria tabs, read once per change of the file."""
    path = os.path.join(folder, rel)
    if not os.path.isfile(path):
        raise FlowError(f"no file {rel} in the exercise: upload the meeting draft first")
    stamp = os.stat(path).st_mtime_ns
    hit = _DRAFTS.get(path)
    if not hit or hit[0] != stamp:
        try:
            hit = (stamp, bd.read_meeting_draft(path))
        except ValueError as e:
            raise FlowError(_not_criteria(folder, rel, str(e)))
        except Exception as e:                          # not a workbook at all
            raise FlowError(f"{rel} is not a readable workbook ({e})")
        _DRAFTS[path] = hit
    return hit[1]


def _not_criteria(folder: str, rel: str, why: str) -> str:
    """Why a file is not a meeting draft, and which files of the exercise are."""
    from ..drafts import read_draft
    from ..parser import parse_workbook
    msg = f"{os.path.basename(rel)}: {why}"
    try:
        cats = read_draft(os.path.join(folder, rel))
        msg = (f"{os.path.basename(rel)} is a category list ({len(cats)} categories), not criteria: a category list "
               f"goes to the Bank page as the client's list")
    except Exception:
        pass
    found = []
    uploads = os.path.join(folder, "uploads")
    for name in sorted(os.listdir(uploads)) if os.path.isdir(uploads) else []:
        if name.lower().endswith(".xlsx") and not name.startswith("~$") and f"uploads/{name}" != rel:
            try:
                if parse_workbook(os.path.join(uploads, name)):
                    found.append(name)
            except Exception:
                continue
    return msg + (f". The criteria drafts in this exercise: {', '.join(found)}" if found else
                  ". Upload the criteria the team drafted with the client (tabs with the header Section, Sub "
                  "Section, Criteria, Marks...)")


def _all_sheets(store: BankStore, folder: str, s: "ag.Session"):
    """What a version's sheets may come from: the bank's, and the job's meeting draft."""
    job = s.job()
    return _sheets(store) + (_meeting_draft(folder, job.draft) if job.draft else [])


def _lock(folder: str) -> threading.Lock:
    return _LOCKS.setdefault(os.path.abspath(folder), threading.Lock())


def _list(store: BankStore, client: str, round: Optional[str], list_id: Optional[int]):
    lists = [l for c in store.contents() if c["code"] == client for l in c["lists"]]
    if list_id is not None:
        chosen = next((l for l in lists if l["id"] == list_id), None)
    else:
        fits = [l for l in lists if l["standing"] == "approved" and (round is None or l["round"] == round)]
        chosen = fits[-1] if fits else None
    if chosen is None:
        raise FlowError(f"no {'category list ' + str(list_id) if list_id else 'approved category list'} for "
                        f"{client}{' round ' + round if round else ''} in the bank: add it on the Bank page")
    return chosen, store.list_items(chosen["id"])


def _prefix(store: BankStore, client: str, round: Optional[str]) -> Optional[str]:
    for s in store.load_sheets(client):
        if s.code and (round is None or s.round == round):
            m = re.match(r"^(.*?)(\d{3})$", s.code)
            if m:
                return m.group(1)
    return None


def _remembered(store: BankStore, client: str, job_id: Optional[str]):
    """What the team asked before and kept, for this job to be offered: on, about the criteria, for every
    client or this client - not this job's own conversation (that is in its history already)."""
    return [c for c in CommentStore(store.path).for_job(client, None, "criteria") if c.job != job_id]


def agent_state(folder: str, bank: Optional[str] = None) -> dict:
    """The conversation and the current version's sheets (each with its source, total and findings)."""
    s = ag.Session(folder)
    if not s.started:
        return {"started": False, "version": 0, "versions": [], "messages": [], "sheets": []}
    st = s.state()
    plans, sources = s.load({x.name: x for x in _all_sheets(_bank(bank), folder, s)})
    sheets = [{"code": p.target.code, "number": int(p.target.code[-3:]), "description": p.target.description,
               "group": p.target.group, "source": sources.get(p.target.code, ""), "questions": len(p.questions),
               "total": p.total(), "findings": len(validate_sheet(to_sheet(p)) + check_template(to_sheet(p)))}
              for p in plans]
    return {"started": True, "client": st["job"]["client"], "draft": st["job"].get("draft"), "version": st["version"],
            "versions": st["versions"], "messages": s.messages(), "sheets": sheets}


def _categories(store: BankStore, client: str, round: Optional[str], list_id: Optional[int]):
    chosen, items = _list(store, client, round, list_id)
    cats = [bd.Category(int(d["id"]), d["description"], d.get("group"), d.get("sub_categories") or [],
                        bool(d.get("individual"))) for d in items if str(d.get("id", "")).isdigit()]
    if not cats:
        raise FlowError(f"list {chosen['id']} has no numbered categories")
    return chosen, cats


def agent_draft_tabs(folder: str, client: str, draft: str, round: Optional[str] = None,
                     list_id: Optional[int] = None, bank: Optional[str] = None) -> dict:
    """The meeting draft's tabs, and for each group of the category list the tab proposed for it (sure, or
    to be checked), so the team confirms before the draft starts."""
    store = _bank(bank)
    chosen, cats = _categories(store, client.strip().upper(), round, list_id)
    tabs = _meeting_draft(folder, draft)
    return {"draft": draft, "list": chosen["id"], "tabs": [t.tab for t in tabs],
            "groups": [asdict(c) for c in bd.propose_tabs(cats, tabs)]}


def agent_start(folder: str, client: str, prefix: Optional[str], job_id: str, round: Optional[str] = None,
                list_id: Optional[int] = None, client_name: str = "", bank: Optional[str] = None,
                draft: Optional[str] = None, tabs: Optional[Dict[str, str]] = None, message: str = "",
                author: str = "", model: Model = Model(), llm=None, brief: str = "") -> dict:
    """The first version of the draft. From the meeting draft (`draft`, a file of the exercise), each group
    taking the tab `tabs` names (group -> tab; groups left out take the proposed tab); without one, every
    category of the client's approved list copied from its closest past sheet. Starting again adds a
    version; the conversation stays. `message`: what the team wants from the draft - the first message the
    agent works through, right after the draft is in."""
    store = _bank(bank)
    client = client.strip().upper()
    chosen, cats = _categories(store, client, round, list_id)
    prefix = prefix or _prefix(store, client, round or chosen.get("round"))
    if not prefix:
        raise FlowError(f"no sheet code to follow for {client}: set the exercise's prefix")
    job = bd.Job(client, prefix, cats, round or chosen.get("round"), job_id, client_name, draft=draft or None)
    meeting = _meeting_draft(folder, draft) if draft else []
    choice = {c.group: c.tab for c in bd.propose_tabs(cats, meeting)} if meeting else {}
    choice.update({g: t for g, t in (tabs or {}).items() if t})
    with _lock(folder):
        try:
            v = ag.start(ag.Session(folder), job, _sheets(store), _remembered(store, client, job_id), meeting, choice)
        except ValueError as e:
            raise FlowError(str(e))
    log.info(f"{client}: draft started from {'the meeting draft ' + draft if draft else 'past work'}, "
             f"list {chosen['id']} ({chosen['name']}): {len(cats)} sheets, version {v}")
    if message.strip():
        from ..llm import LLMError
        from ..privacy import PrivacyError
        try:
            agent_message(folder, message, author, model, bank, llm, brief)
        except (FlowError, LLMError, PrivacyError) as e:    # the draft is in; the conversation says why
            log.info(f"the draft is in; its first message was not worked: {e}")
    return agent_state(folder, bank)


def agent_message(folder: str, text: str, author: str = "", model: Model = Model(), bank: Optional[str] = None,
                  llm=None, brief: str = "") -> dict:
    """One message from the team. The agent works on the draft and replies; a changed draft is a new
    version. `llm` replaces the configured model (tests)."""
    text = (text or "").strip()
    if not text:
        raise FlowError("write a message first")
    s = ag.Session(folder)
    if not s.started:
        raise FlowError("start the draft first")
    if llm is None:
        runs, why = model.wanted()
        if not runs:                                    # the message is kept: it can be sent again
            asked = s.add({"role": "team", "text": text, "author": author, "version": s.state()["version"]})
            s.add({"role": "system", "text": f"The AI is not available ({why}); the draft is unchanged. Send the "
                   "message again when it works.", "version": s.state()["version"], "answers": asked["id"],
                   "error": True})
            raise FlowError(f"the AI is not available: {why}")
        from ..llm import make_llm
        llm = make_llm(model.name)
    store = _bank(bank)
    lock = _lock(folder)
    if not lock.acquire(blocking=False):
        raise FlowError("the agent is still working on the previous message")
    try:
        job = s.job()
        out = ag.turn(s, _all_sheets(store, folder, s), llm, text, author, log.info,
                      remembered=_remembered(store, job.client, job.id), brief=brief)
    finally:
        lock.release()
    CommentStore(store.path).add(ag.Comment(text, said_by=author or "team", written_by=author or "", client=job.client,
                                            job=job.id, kind="specific", about="criteria",
                                            origin=f"conversation, message {out['message']}"))
    log.info(f"reply: {out['reply'][:200]}")
    return out


def agent_undo(folder: str, bank: Optional[str] = None) -> dict:
    s = ag.Session(folder)
    if not s.started:
        raise FlowError("there is no draft yet")
    with _lock(folder):
        if s.undo() is None:
            raise FlowError("nothing to undo: this is the first version")
    return agent_state(folder, bank)


def agent_sheet(folder: str, code: str, bank: Optional[str] = None) -> dict:
    """One sheet of the current version, row by row; rows the last reply changed are marked."""
    s = ag.Session(folder)
    if not s.started:
        raise FlowError("there is no draft yet")
    plans, sources = s.load({x.name: x for x in _all_sheets(_bank(bank), folder, s)})
    p = next((p for p in plans if p.target.code == code), None)
    if p is None:
        raise FlowError(f"no sheet {code} in the draft")
    last = next((m for m in reversed(s.messages()) if m["role"] == "agent"), None)
    touched = {c["question"] for c in (last or {}).get("changes", []) if c["sheet"] == code} | \
              {c["detail"] for c in (last or {}).get("changes", []) if c["sheet"] == code and c["what"] == "reworded"}
    rows = []
    for x in p.rows:
        if x.kind != "question":
            rows.append({"kind": x.kind})
            continue
        r = asdict(x.row)
        rows.append({"kind": "question", "section_key": section_key(x.row.section), "changed": x.row.criteria in touched,
                     **{k: r[k] for k in ("section", "sub_section", "criteria", "marks", "system", "compliance",
                                          "eligibility", "archive_short_name", "acronym", "answer_type", "mandatory",
                                          "attachment", "compliance_attach", "options", "option_scores",
                                          "gate_question", "applies_to", "verify_against")}})
    return {"code": code, "description": p.target.description, "group": p.target.group,
            "source": sources.get(code, ""), "total": p.total(), "rows": rows}


def agent_export(folder: str, out: str, bank: Optional[str] = None) -> dict:
    """The current version as the upload workbook, and the check of it."""
    s = ag.Session(folder)
    if not s.started:
        raise FlowError("there is no draft yet")
    store = _bank(bank)
    plans, _ = s.load({x.name: x for x in _all_sheets(store, folder, s)})
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    Writer(template_loader=store.template).write(plans, out, enforce_total=False)
    findings = check_workbook(out, s.job().client)
    errors = sum(f.severity == "error" for f in findings)
    log.info(f"wrote {out}: version {s.state()['version']}, {len(plans)} sheets; check: {errors} errors, "
             f"{len(findings) - errors} warnings")
    return {"workbook": out, "version": s.state()["version"], "errors": errors, "warnings": len(findings) - errors}


# --- step 1: the category list, as a conversation ----------------------------------------------------------

def _bank_or_new(bank: Optional[str]) -> BankStore:
    """The bank; an empty one when there is none yet (a first client's list has no past lists to look at)."""
    from ..paths import current
    return BankStore(bank or current().bank)


def _bank_lists(store: BankStore) -> List[dict]:
    """Every category list in the bank, with its categories, for the list agent's tools."""
    out = []
    for c in store.contents():
        for l in c["lists"]:
            out.append({**l, "client": c["code"], "items": store.list_items(l["id"])})
    return sorted(out, key=lambda l: (l["added"], l["id"]))


def _remembered_lists(store: BankStore, client: str, job_id: Optional[str]):
    return [c for c in CommentStore(store.path).for_job(client, None, "list") if c.job != job_id]


def list_state(folder: str) -> dict:
    s = la.ListSession(folder)
    if not s.started:
        return {"started": False, "version": 0, "versions": [], "messages": [], "items": []}
    st, job = s.state(), s.list_job()
    msgs = s.messages()
    last = next((m for m in reversed(msgs) if m["role"] == "agent"), None)
    touched = {c["sheet"] for c in (last or {}).get("changes", []) if c["sheet"]} if last and \
        last.get("version") == st["version"] else set()
    return {"started": True, "client": job.client, "file": job.file, "tabs": job.tabs, "version": st["version"],
            "versions": st["versions"], "messages": msgs, "approved": st.get("approved"),
            "items": [{**asdict(d), "changed": d.id in touched} for d in s.items()]}


def list_version(folder: str, version: int) -> dict:
    """One version of the list as it stood, and the categories the reply that made it changed (by the
    numbers that version shows)."""
    s = la.ListSession(folder)
    if not s.started or version not in s.state()["versions"]:
        raise FlowError(f"no version {version} of the list")
    made = next((m for m in s.messages() if m["role"] == "agent" and m.get("version") == version), None)
    touched = {c["sheet"] for c in (made or {}).get("changes", []) if c["sheet"]}
    return {"version": version, "items": [{**asdict(d), "changed": d.id in touched} for d in s.items(version)]}


def list_start(folder: str, client: str, job_id: str, file: str, tabs: List[str], items: List[dict],
               message: str = "", author: str = "", brief: str = "", model: Model = Model(),
               bank: Optional[str] = None, llm=None) -> dict:
    """The list's first version: the client's draft as read in step 1 (`items`), then the team's message."""
    if not items:
        raise FlowError("read the client's draft first")
    store = _bank_or_new(bank)
    fields = set(la.Draft.__dataclass_fields__)
    drafts = [la.Draft(**{k: v for k, v in d.items() if k in fields}) for d in items]
    client = client.strip().upper()
    with _lock(folder + "#list"):
        la.start(la.ListSession(folder), la.ListJob(client, job_id, file, list(tabs or [])), drafts,
                 _remembered_lists(store, client, job_id))
    if message.strip():
        from ..llm import LLMError
        from ..privacy import PrivacyError
        try:
            list_message(folder, message, author, model, bank, llm, brief)
        except (FlowError, LLMError, PrivacyError) as e:
            log.info(f"the list is in; its first message was not worked: {e}")
    return list_state(folder)


def list_message(folder: str, text: str, author: str = "", model: Model = Model(), bank: Optional[str] = None,
                 llm=None, brief: str = "") -> dict:
    text = (text or "").strip()
    if not text:
        raise FlowError("write a message first")
    s = la.ListSession(folder)
    if not s.started:
        raise FlowError("start the list first")
    if llm is None:
        runs, why = model.wanted()
        if not runs:
            asked = s.add({"role": "team", "text": text, "author": author, "version": s.state()["version"]})
            s.add({"role": "system", "text": f"The AI is not available ({why}); the list is unchanged. Send the "
                   "message again when it works.", "version": s.state()["version"], "answers": asked["id"],
                   "error": True})
            raise FlowError(f"the AI is not available: {why}")
        from ..llm import make_llm
        llm = make_llm(model.name)
    store = _bank_or_new(bank)
    lock = _lock(folder + "#list")
    if not lock.acquire(blocking=False):
        raise FlowError("the agent is still working on the previous message")
    try:
        job = s.list_job()
        out = la.turn(s, llm, text, _bank_lists(store), author, log.info,
                      _remembered_lists(store, job.client, job.id), brief=brief)
    finally:
        lock.release()
    CommentStore(store.path).add(ag.Comment(text, said_by=author or "team", written_by=author or "", client=job.client,
                                            job=job.id, kind="specific", about="list",
                                            origin=f"list conversation, message {out['message']}"))
    log.info(f"reply: {out['reply'][:200]}")
    return out


def list_undo(folder: str) -> dict:
    s = la.ListSession(folder)
    if not s.started:
        raise FlowError("there is no list yet")
    with _lock(folder + "#list"):
        if s.undo() is None:
            raise FlowError("nothing to undo: this is the first version")
    return list_state(folder)


def list_approve(folder: str, round: str, out: str, bank: Optional[str] = None) -> dict:
    """The client approved the list: the current version, numbered 1, 2, 3..., is written as the client's
    list and stored in the bank as its approved list for `round`. The criteria (step 2) start from it."""
    s = la.ListSession(folder)
    if not s.started:
        raise FlowError("there is no list yet")
    if not (round or "").strip():
        raise FlowError("say which round the list is for, e.g. 2027-2028")
    store = _bank_or_new(bank)
    job, v = s.list_job(), s.state()["version"]
    items = la.renumber(la.regroup(s.items()))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    from ..drafts import write_list
    write_list(items, out, f"{job.client}: category list, round {round.strip()}")
    with open(out, "rb") as fh:
        content = fh.read()
    from ..store import Source
    lid = store.add_list(os.path.basename(out), content, [], items,
                         Source("approved", round.strip(), note=f"approved in the conversation, version {v}",
                                client=job.client))
    st = s.state()
    st["approved"] = {"version": v, "list": lid, "round": round.strip(), "file": out}
    s._save_state(st)
    s.add({"role": "system", "text": f"Approved: version {v} ({len(items)} categories) is {job.client}'s approved "
           f"list for round {round.strip()} in the bank. The criteria (step 2) start from it.", "version": v})
    log.info(f"{job.client}: list version {v} approved for round {round.strip()} (bank list {lid})")
    return {"list": lid, "version": v, "categories": len(items), "workbook": out}
