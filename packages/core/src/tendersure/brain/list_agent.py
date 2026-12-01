"""The category list's conversation (spec 22 D): step 1 of a job, before its criteria.

The first version is the client's draft list as read in step 1 (as written: its numbers, groups and
sub-categories). The team writes what it wants; the agent works on the list with its tools - past approved
lists in the bank first, the web when they have no answer - and replies with what it changed and where, or
asks one question when it needs something it cannot find. Each reply that changes the list is a version;
undo steps back one. Numbers are given again after each change (1, 2, 3... in the list's order) and groups
are kept together. When the client approves, the current version is stored in the bank as the client's
approved list, and the criteria are drafted for it (step 2).

Nothing about any client is written here: what a client wants comes from the team's messages, kept as
comments about the list.

The tools (all general):
  overview      the list as it stands
  find          the categories matching words
  lists         the category lists in the bank (whose, standing, round, groups)
  past          how past lists worded a category
  edit          reword, remove, add, merge, split, move to a group, rename or order groups, set
                sub-categories, take the items a title lists into sub-categories, title case, mark that
                individual consultants may apply
  take_wording  for each category, the wording of the closest category of another list, when close enough
  take_groups   another list's group headings (and their order) for the categories that match it
  check         repetition, near-duplicates, numbers or bullets in a description, unbalanced brackets
  remembered    what the team asked before about lists, offered
  web           the internet, when the bank has no answer
"""

import difflib
import re
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from ..drafts import Draft, title_case
from ..parser import normalise
from ..similarity import tokens
from .agent import Session, _history, _match, _steps, _words, loop, web_search
from .build import Change
from .comments import Comment

SUBDIR = "list-agent"

SYSTEM = """You work with a procurement team that prepares a client's supplier-prequalification category list:
the categories of goods, services and works that suppliers prequalify for, numbered, under group headings,
each with optional sub-categories. The client sends a draft; the team refines it with the client in a
conversation with you. The approved list is what suppliers choose from, and one criteria sheet is written
for each of its categories.

How you work:
- Do what the team asks, in full, everywhere it reaches. Look before you change: find the categories (their
  wording can differ from the team's words). When the request is about wording or grouping, see how past
  approved lists did it (past); a change of form (capitals, taking the items a title lists into
  sub-categories, numbering) needs no past list.
- Your steps are limited (about 20 for a message). One edit can change many categories: name them all in
  "categories", and reword many at once with "texts". Finish what was asked; do not stop to offer the rest
  ("let me know if you would like ..."). If steps run short, say what is left.
- Answer from the bank first: the approved lists of past clients (lists, past, take_wording, take_groups).
  Only when they have no answer, search the internet with web, and say what came from the web and from
  which source.
- A broad request (review, improve, remove repetition, make consistent, advise) is yours to decide: make the
  changes you judge right and give your reason for each.
- Keep what the team did not ask to change: a request about spacing or punctuation changes no words.
  Never invent categories the team did not ask for.
- Numbers are given again after your reply, in the list's order; within your steps, use the numbers the
  list shows (a category you add is "new1", "new2"...).
- Ask one short question, and change nothing, only when you need content you cannot find (a screenshot, an
  attachment, cut-off text) or when the request could mean two changes with different results.
- When done, reply in plain words: what you changed and where (which categories) and why, and anything you
  could not do. Describe only what your edits' results show (each lists the words it changed in each
  category). Do not quote the old wordings: the team sees each change with its old and new wording. If check found problems you did not fix, name them at the end, so the team can ask. The team can undo your whole reply with one click, so do not ask for permission.

Each answer is one step, as JSON: {"tool": "<a tool name, or empty when you reply>", "args": "<the tool's
arguments as a JSON object, in a string>", "reply": "<your reply to the team, when tool is empty>"}.

Tools (arguments):
- overview {}: the list as it stands.
- find {"text": words}: the categories that match.
- lists {}: the category lists in the bank, each with its id, client, standing and groups: this client's
  first, then other clients' approved lists, then their drafts (a draft is not approved work).
- past {"text": words, "client": a client, "standing": approved|draft|past}: how past lists worded it.
- edit {"action": "reword" | "remove" | "add" | "merge" | "split" | "move" | "rename_group" | "order_groups"
  | "sub_categories" | "itemize" | "title_case" | "individual", "categories": [numbers] or "all", "text": a wording
  (reword, add, merge), "texts": {number: its new wording} (reword: many categories in one step), "group": a group (add, move, rename_group: the old name), "into": [wordings]
  (split), "groups": [group names in order] (order_groups), "sub_categories": [items] (add, sub_categories:
  replaces them), "add": [items], "remove": [items] (sub_categories), "value": true|false (individual),
  "after": a number (add: place it after), "up_to": a word (itemize), "why": your reason}.
  itemize takes the items a title lists (in its brackets, or after "e.g.", "i.e.", "including"...) into its
  sub-categories and shortens the title; with "up_to" the title is kept up to and including that word.
  "etc." is left out and sub-categories it has are kept. Its result shows each new title and its items:
  read them, and fix any item with sub_categories.
- take_wording {"source": a list id or a client, "categories": [numbers] or "all", "min_alike": 0..1
  (default 0.6), "groups": true to take its group too, "sub_categories": true to take its sub-categories
  too (never when it would drop some of ours: those are kept and reported), "why": your reason}.
- take_groups {"source": a list id or a client, "order": true to order the groups as it does, "why": your
  reason}.
- check {}: repetition, near-duplicates, and slips in the wording (spacing, brackets, "etc").
- remembered {"text": words (optional)}: what the team asked before about lists. Apply one only when the
  team asks you to.
- web {"question": a question in words}: search the internet when the bank has no answer."""


@dataclass
class ListJob:
    client: str
    id: Optional[str] = None            # the exercise
    file: str = ""                      # the client's draft, as read in step 1
    tabs: List[str] = field(default_factory=list)
    round: Optional[str] = None


class ListSession(Session):
    def __init__(self, folder: str):
        super().__init__(folder, SUBDIR)

    def list_job(self) -> ListJob:
        return ListJob(**self.state()["job"])

    def items(self, version: Optional[int] = None) -> List[Draft]:
        return [Draft(**d) for d in self.load_payload(version)["items"]]

    def save_items(self, items: List[Draft]) -> int:
        return self.save_payload({"items": [asdict(d) for d in items]})


def regroup(items: List[Draft], order: Sequence[str] = ()) -> List[Draft]:
    """Each group's categories together, groups in `order` first, then as they first appear."""
    seen: List[Optional[str]] = [g for g in order]
    for d in items:
        if d.group not in seen:
            seen.append(d.group)
    rank = {g: i for i, g in enumerate(seen)}
    return sorted(items, key=lambda d: rank[d.group])          # stable: the order inside a group stays


def renumber(items: List[Draft]) -> List[Draft]:
    for i, d in enumerate(items, 1):
        d.id = str(i)
    return items


def _plain(text: str) -> set:
    return {t for t in tokens(text) if "_" not in t and not t.isdigit()}     # a leading "4" is no difference


def alike(a: str, b: str) -> float:
    """How alike two category wordings are, 0..1 (the words they share, filler words left out)."""
    x, y = _plain(a), _plain(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def covers(words: str, text: str) -> float:
    """How much of `words` is in `text`, 0..1: a few words looked for in a long wording."""
    x, y = _plain(words), _plain(text)
    return len(x & y) / len(x) if x else 0.0


# --- the items a title lists -------------------------------------------------------------------------------

_MARK = r"(?:e\.\s?g\.|eg\.|i\.\s?e\.|ie\.|including|such as|for example|namely)"
_LEAD = re.compile(r"^(?:and|or|&|" + _MARK + r")(?:[,:]?\s+|[,:]?$)", re.I)
_CONNECTOR = re.compile(r"(?:,\s*|\s+)" + _MARK + r"[,:]?\s+", re.I)
_ETC = r",?\s*\b(?:etc|and so on)\b\.*\s*"


def _brackets(s: str) -> List[tuple]:
    """The outermost brackets: (where "(" is, where its ")" is)."""
    out, depth, start = [], 0, 0
    for i, ch in enumerate(s):
        if ch == "(":
            start = i if depth == 0 else start
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if depth == 0:
                out.append((start, i))
    return out


def _outside(s: str, at: int) -> bool:
    return not any(a < at < b for a, b in _brackets(s))


def _parts(s: str) -> List[str]:
    """`s` cut at its commas and semicolons outside brackets, and at "and" after a bracket ("A (x, y) and B");
    a part that is all one bracket is opened."""
    for m in reversed([m for m in re.finditer(r"\)\s+and\s+", s) if _outside(s, m.start() + 1)]):
        s = s[:m.start() + 1] + "," + s[m.end():]
    out, depth, cur = [], 0, ""
    for ch in s + ",":
        depth += (ch == "(") - (ch == ")" and depth > 0)
        if ch in ",;" and depth == 0:
            p = cur.strip()
            whole = _brackets(p)
            if p.startswith("(") and whole and whole[0] == (0, len(p) - 1):
                out += _parts(p[1:-1])
            else:
                out.append(cur)
            cur = ""
        else:
            cur += ch
    return out


def _item(x: str) -> str:
    x = re.sub(r"(\w)\(", r"\1 (", x)                                   # "Aids(mobility" -> "Aids (mobility"
    x = re.sub(_ETC + r"(?=\))", "", x, flags=re.I)                     # "(A, B, etc.)" -> "(A, B)"
    x = re.sub(r"\(\s*" + _MARK + r"[,:]?\s*", "(", x, flags=re.I)      # "(e.g. A, B)" -> "(A, B)"
    x = re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", " ".join(x.split()))).strip(" ,;:")
    while _LEAD.match(x):
        x = _LEAD.sub("", x, count=1)
    return re.sub(_ETC + r"$", "", x, flags=re.I).strip(" ,;:.")


def itemize(description: str, up_to: str = "") -> tuple:
    """A title that lists its items, cut in two: (the title, the items, how it was cut). The title is kept up
    to and including the word `up_to` when given (outside brackets); otherwise the items are what follows
    "e.g.", "i.e.", "including"... or the bracket that ends the title. "etc." is left out. No items when the
    title lists none."""
    s, how, cut = description, "", None
    if up_to.strip():
        word = next((m for m in re.finditer(r"\b" + re.escape(up_to.strip()) + r"\w*", s, re.I)
                     if _outside(s, m.start())), None)
        if word:
            cut, how = (s[:word.end()], s[word.end():]), f'kept up to "{word.group(0)}"'
        else:
            how = f'"{up_to.strip()}" is not in it outside brackets, so '
    if cut is None:
        found = [(m.start(), s[:m.start()], s[m.end():], f'items after "{m.group(0).strip(" ,:")}"')
                 for m in _CONNECTOR.finditer(s) if _outside(s, m.start())]
        found += [(a, s[:a] + s[b + 1:], s[a + 1:b], "items in its brackets") for a, b in _brackets(s)
                  if re.match(r"\s*" + _MARK, s[a + 1:b], re.I)]
        ends = [(a, b) for a, b in _brackets(s) if not s[b + 1:].strip(" .,;")]
        if found:
            _, title, rest, why = min(found, key=lambda f: f[0])
        elif ends:
            a, b = ends[-1]
            title, rest, why = s[:a], s[a + 1:b], "items in its last brackets"
        else:
            return description, [], how + "no items are listed in it"
        cut, how = (title, rest), how + why
    title = re.sub(r"(\w)\(", r"\1 (", " ".join(cut[0].split())).rstrip(" ,;:-")
    items = list(dict.fromkeys(x for x in (_item(p) for p in _parts(cut[1])) if x))
    if not title or not items:
        return description, [], how + ", but no items are listed after it" if title else "it would leave no title"
    return title, items, how


SLIPS = [                                   # spacing and punctuation slips that check names
    ("no space before a bracket", r"\w\("),
    ("a space inside a bracket", r"\(\s|\s\)"),
    ('"etc" without its full stop', r"\betc\b(?!\.)"),
    ("no space after a comma", r",(?=[^\s\d])"),
    ("a double space", r"\S\s{2,}\S"),
    ("ends with a full stop", r"(?<!\betc)\.\s*$"),
]


class ListTools:
    def __init__(self, job: ListJob, items: List[Draft], lists: Sequence[dict], message: Comment,
                 changes: List[Change], remembered: Sequence[Comment] = (),
                 web: Optional[Callable[[str], tuple]] = None):
        self.job, self.items, self.lists = job, items, list(lists)
        self.message, self.changes, self.remembered, self.web = message, changes, list(remembered), web
        self.added = 0

    def run(self, name: str, args: dict) -> str:
        fn = getattr(self, f"tool_{name}", None)
        if fn is None:
            return ("error: no tool '{}'; use one of overview, find, lists, past, edit, take_wording, take_groups, "
                    "check, remembered, web").format(name)
        try:
            return fn(**args)
        except TypeError as e:
            return f"error: wrong arguments for {name} ({e})"
        except (ValueError, KeyError) as e:
            return f"error: {e}"

    # --- looking ---------------------------------------------------------------------------------------

    def _line(self, d: Draft) -> str:
        return (f"{d.id} | {d.group or '-'} | {d.description}" +
                (f" | sub-categories: {'; '.join(d.sub_categories)}" if d.sub_categories else "") +
                (" | individual consultants may apply" if d.individual else "") +
                (f" | codes: {', '.join(d.codes)}" if d.codes else ""))

    def tool_overview(self) -> str:
        return "\n".join(self._line(d) for d in self.items) or "the list is empty"

    def tool_find(self, text: str = "") -> str:
        words = _words(text)
        found = [d for d in self.items if _match(words, f"{d.description} {' '.join(d.sub_categories)}") >= 0.5]
        return "\n".join(self._line(d) for d in found[:40]) or "no category matches"

    def _ordered_lists(self) -> List[dict]:
        """This client's lists first, then other clients' approved lists, then their other lists (a draft is
        not approved work), newest first within each."""
        own = (self.job.client or "").upper()
        rank = lambda l: (l["client"].upper() != own, l["standing"] != "approved", -int(l["id"]))
        return sorted(self.lists, key=rank)

    def tool_lists(self) -> str:
        if not self.lists:
            return "the bank holds no category list"
        own = (self.job.client or "").upper()
        return "\n".join(f"list {l['id']}: {l['client']}{' (this client)' if l['client'].upper() == own else ''} "
                         f"{l['standing']}{' round ' + l['round'] if l.get('round') else ''}"
                         f", {len(l['items'])} categories, '{l['name']}'; groups: "
                         f"{', '.join(dict.fromkeys(i.get('group') or '-' for i in l['items']))}"
                         for l in self._ordered_lists())

    def tool_past(self, text: str = "", client: str = "", standing: str = "") -> str:
        if not text.strip():
            return "error: past needs the words to look for in text (e.g. a category's description)"
        found = []
        for l in self._ordered_lists():
            if (client and l["client"].upper() != client.upper()) or (standing and l["standing"] != standing):
                continue
            for i in l["items"]:
                a, c = alike(text, i["description"]), covers(text, i["description"])
                if a >= 0.2 or c >= 0.5:
                    found.append((a, l, i, c))
        found.sort(key=lambda x: (-x[3], -x[0]))
        return "\n".join(f'"{i["description"]}" [{i.get("group") or "-"}] in list {l["id"]} ({l["client"]} '
                         f'{l["standing"]}), {round(a * 100)}% alike' +
                         (f" | sub-categories: {'; '.join(i['sub_categories'])}" if i.get("sub_categories") else "")
                         for a, l, i, _ in found[:15]) or "no past list has it"

    def tool_check(self) -> str:
        out = []
        seen: Dict[str, Draft] = {}
        for d in self.items:
            k = normalise(d.description)
            if k in seen:
                out.append(f"{d.id} repeats {seen[k].id}: {d.description}")
            seen.setdefault(k, d)
            if re.match(r"^\s*(\d+[.)]?\s|[-•·▪●*]\s*)", d.description):
                out.append(f"{d.id} starts with a number or a bullet: {d.description}")
            if d.description.count("(") != d.description.count(")"):
                out.append(f"{d.id} has unbalanced brackets: {d.description}")
            if len(set(map(normalise, d.sub_categories))) < len(d.sub_categories):
                out.append(f"{d.id} repeats a sub-category")
        pairs = [(alike(a.description, b.description), a, b) for i, a in enumerate(self.items)
                 for b in self.items[i + 1:]]
        for s, a, b in sorted((p for p in pairs if p[0] >= 0.6), key=lambda p: -p[0])[:15]:
            out.append(f"{a.id} and {b.id} are {round(s * 100)}% alike: {a.description} / {b.description}")
        for slip, pattern in SLIPS:
            hit = [d.id for d in self.items if any(re.search(pattern, t) for t in [d.description, *d.sub_categories])]
            if hit:
                out.append(f"{slip}: {', '.join(hit)}")
        if any(d.group for d in self.items) and any(not d.group for d in self.items):
            out.append("categories without a group: " + ", ".join(d.id for d in self.items if not d.group))
        return "\n".join(out) or "no findings"

    def tool_remembered(self, text: str = "") -> str:
        words = _words(text)
        found = [c for c in self.remembered if _match(words, c.text) >= 0.5]
        return "\n".join(f"- ({c.client or 'every client'}; {c.origin or 'kept'}) {c.text}" for c in found[:40]) \
            or "nothing kept" + (" matches" if words else "")

    def tool_web(self, question: str) -> str:
        if self.web is None:
            return "error: web search is not available with this model"
        answer, sources = self.web(question)
        cited = "; ".join(f"{x.get('title') or x.get('uri')} ({x.get('uri')})" for x in sources[:6])
        return (answer or "nothing found") + (f"\nsources: {cited}" if cited else "\nsources: none given")

    # --- changing --------------------------------------------------------------------------------------

    def _get(self, n) -> Draft:
        d = next((d for d in self.items if d.id == str(n).strip()), None)
        if d is None:
            raise KeyError(f"no category {n} in the list")
        return d

    def _chosen(self, categories) -> List[Draft]:
        if categories in (None, "", "all"):
            return list(self.items)
        if not isinstance(categories, list):
            categories = [categories]
        return [self._get(n) for n in categories]

    def _note(self, d: Optional[Draft], what: str, before: str, after: str, why: str):
        self.changes.append(Change(d.id if d else "", what, before, after, self.message.id, why))

    def tool_edit(self, action: str, categories=None, text: str = "", texts=None, group: str = "", into=None, groups=None,
                  sub_categories=None, add=None, remove=None, value=None, after=None, up_to: str = "",
                  why: str = "") -> str:
        before, said = len(self.changes), []
        chosen = lambda: self._chosen(categories)
        if action == "reword":
            if texts is not None and not isinstance(texts, dict):
                raise ValueError("texts is an object: {number: its new wording}")
            pairs = [(self._get(n), str(t).strip()) for n, t in texts.items()] if texts else \
                [(d, text.strip()) for d in chosen()]
            if not pairs or not all(t for _, t in pairs):
                raise ValueError("reword needs the new wording in text, or texts: {number: its new wording}")
            for d, t in pairs:
                if d.description != t:
                    self._note(d, "reworded", d.description, t, why)
                    d.description = t
        elif action == "remove":
            for d in chosen():
                self.items.remove(d)
                self._note(d, "removed", d.description, "", why)
        elif action == "add":
            if not text.strip():
                raise ValueError("add needs the category's wording in text")
            self.added += 1
            d = Draft(f"new{self.added}", text.strip(), group or None, list(sub_categories or []))
            at = self.items.index(self._get(after)) + 1 if after else \
                max((i + 1 for i, x in enumerate(self.items) if x.group == d.group), default=len(self.items))
            self.items.insert(at, d)
            self._note(d, "added", "", d.description, why)
        elif action == "merge":
            ds = chosen()
            if len(ds) < 2 or not text.strip():
                raise ValueError("merge needs two or more categories and the merged wording in text")
            keep = ds[0]
            subs = list(dict.fromkeys(s for d in ds for s in d.sub_categories))
            self._note(keep, "merged", " + ".join(f"{d.id}: {d.description}" for d in ds), text, why)
            keep.description, keep.sub_categories = text.strip(), subs
            keep.individual = any(d.individual for d in ds)
            keep.codes = list(dict.fromkeys(c for d in ds for c in d.codes))
            if group:
                keep.group = group
            for d in ds[1:]:
                self.items.remove(d)
        elif action == "split":
            d = chosen()[0]
            parts = [t.strip() for t in into or [] if t and t.strip()]
            if len(parts) < 2:
                raise ValueError("split needs two or more wordings in into")
            at = self.items.index(d)
            self.items.remove(d)
            for j, t in enumerate(parts):
                self.added += 1
                new = Draft(f"new{self.added}", t, d.group, [], individual=d.individual)
                self.items.insert(at + j, new)
            self._note(d, "split", d.description, " / ".join(parts), why)
        elif action == "move":
            if not group.strip():
                raise ValueError("move needs the group")
            for d in chosen():
                if d.group != group:
                    self._note(d, "moved", d.group or "-", group, why)
                    d.group = group
        elif action == "rename_group":
            if not group or not text.strip():
                raise ValueError("rename_group needs the old name in group and the new one in text")
            hit = [d for d in self.items if (d.group or "") == group]
            if not hit:
                raise KeyError(f"no group '{group}'")
            for d in hit:
                d.group = text.strip()
            self._note(None, "group renamed", group, text.strip(), why)
        elif action == "order_groups":
            self.items[:] = regroup(self.items, groups or [])
            self._note(None, "groups ordered", "", ", ".join(groups or []), why)
        elif action == "sub_categories":
            for d in chosen():
                old = list(d.sub_categories)
                subs = list(sub_categories) if sub_categories is not None else list(d.sub_categories)
                subs += [s for s in add or [] if s not in subs]
                subs = [s for s in subs if normalise(s) not in {normalise(r) for r in remove or []}]
                if subs != old:
                    d.sub_categories = subs
                    self._note(d, "sub-categories", "; ".join(old), "; ".join(subs), why)
        elif action == "itemize":
            for d in chosen():
                title, items, how = itemize(d.description, up_to or "")
                if not items:
                    said.append(f"{d.id}: unchanged, {how}")
                    continue
                have = {normalise(x) for x in d.sub_categories}
                subs = d.sub_categories + [x for x in items if normalise(x) not in have]
                if title != d.description:
                    self._note(d, "reworded", d.description, title, why)
                if subs != d.sub_categories:
                    self._note(d, "sub-categories", "; ".join(d.sub_categories), "; ".join(subs), why)
                d.description, d.sub_categories = title, subs
                said.append(f"{d.id}: {how}")
        elif action == "title_case":
            for d in chosen():
                new, subs = title_case(d.description), [title_case(s) for s in d.sub_categories]
                if new != d.description or subs != d.sub_categories:
                    self._note(d, "title case", d.description, new, why)
                    d.description, d.sub_categories = new, subs
        elif action == "individual":
            for d in chosen():
                if d.individual != bool(value):
                    d.individual = bool(value)
                    self._note(d, "individual consultants", "", "may apply" if value else "firms only", why)
        else:
            return (f"error: no action '{action}'; use reword, remove, add, merge, split, move, rename_group, "
                    "order_groups, sub_categories, itemize, title_case, individual")
        self.items[:] = regroup(self.items)
        return self._report(before) + "".join(f"\n{x}" for x in said)

    def _source(self, source) -> dict:
        s = str(source).strip()
        if s.isdigit():
            hit = next((l for l in self.lists if str(l["id"]) == s), None)
        else:
            mine = [l for l in self.lists if l["client"].upper() == s.upper()]
            hit = next((l for l in reversed(mine) if l["standing"] == "approved"), mine[-1] if mine else None)
        if hit is None:
            raise KeyError(f"no list '{source}' in the bank (see lists)")
        return hit

    def tool_take_wording(self, source, categories="all", min_alike: float = 0.6, groups: bool = False,
                          sub_categories: bool = False, why: str = "") -> str:
        l, before, kept = self._source(source), len(self.changes), []
        for d in self._chosen(categories):
            best = max(l["items"], key=lambda i: alike(d.description, i["description"]), default=None)
            if best is None:
                continue
            a = alike(d.description, best["description"])
            if a < float(min_alike):
                continue
            if " ".join(best["description"].lower().split()) != " ".join(d.description.lower().split()):
                self._note(d, "reworded", d.description, best["description"],
                           why or f"list {l['id']} ({l['client']}), {round(a * 100)}% alike")
                d.description = best["description"]
            if groups and best.get("group") and best["group"] != d.group:
                self._note(d, "moved", d.group or "-", best["group"], why or f"as list {l['id']} groups it")
                d.group = best["group"]
            theirs = list(best.get("sub_categories") or [])
            if sub_categories and theirs and theirs != d.sub_categories:
                lost = [x for x in d.sub_categories if normalise(x) not in {normalise(t) for t in theirs}]
                if lost:                                # never shorten ours: say so instead
                    kept.append(f"{d.id} kept its {len(d.sub_categories)} sub-categories (list {l['id']} has "
                                f"{len(theirs)}; it lacks {'; '.join(lost[:3])}{'...' if len(lost) > 3 else ''})")
                else:
                    self._note(d, "sub-categories", "; ".join(d.sub_categories), "; ".join(theirs),
                               why or f"as list {l['id']} has them")
                    d.sub_categories = theirs
        self.items[:] = regroup(self.items)
        return self._report(before) + ("\n" + "\n".join(kept) if kept else "")

    def tool_take_groups(self, source, order: bool = True, why: str = "") -> str:
        l, before = self._source(source), len(self.changes)
        for d in self.items:
            best = max(l["items"], key=lambda i: alike(d.description, i["description"]), default=None)
            if best and best.get("group") and alike(d.description, best["description"]) >= 0.3 \
                    and best["group"] != d.group:
                self._note(d, "moved", d.group or "-", best["group"], why or f"as list {l['id']} groups it")
                d.group = best["group"]
        theirs = list(dict.fromkeys(i.get("group") for i in l["items"] if i.get("group")))
        self.items[:] = regroup(self.items, theirs if order else [])
        return self._report(before)

    def _report(self, before: int) -> str:
        """What an edit changed: how many, where, and the changed words of each, so the reply says what was
        done rather than what was meant."""
        new = self.changes[before:]
        if not new:
            return "nothing changed"
        where = sorted({c.sheet for c in new if c.sheet}, key=lambda x: (not x.isdigit(), int(x) if x.isdigit() else 0, x))
        lines = [(f"{c.sheet}: " if c.sheet else "") + _what(c) for c in new[:SHOWN]]
        lines += [f"... and {len(new) - SHOWN} more"] if len(new) > SHOWN else []
        return f"{len(new)} changes" + (f" to categories {', '.join(where)}" if where else "") + \
            "".join(f"\n{x[:300]}" for x in lines)


SHOWN = 30                                  # the changes an edit's result spells out


def changed_words(before: str, after: str) -> str:
    """What changed between two wordings, word by word: '"a" -> "b"; added "c"; removed "d"'."""
    x, y, out = before.split(), after.split(), []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
        old, new = " ".join(x[i1:i2]), " ".join(y[j1:j2])
        out += [f'"{old}" -> "{new}"'] if op == "replace" else [f'removed "{old}"'] if op == "delete" else \
            [f'added "{new}"'] if op == "insert" else []
    return "; ".join(out) or "the same words"


def _what(c: Change) -> str:
    if c.what in ("reworded", "title case"):
        return changed_words(c.question, c.detail)
    if c.what == "sub-categories":
        old, new = [x for x in c.question.split("; ") if x], [x for x in c.detail.split("; ") if x]
        gone, added = [x for x in old if x not in new], [x for x in new if x not in old]
        return "sub-categories: " + ("; ".join(([f"removed {', '.join(map(repr, gone))}"] if gone else []) +
                                              ([f"added {', '.join(map(repr, added))}"] if added else []))
                                     or "the same, in another order")
    if c.what == "removed":
        return f'removed "{c.question}"'
    if c.what in ("added", "merged", "split"):
        return f'{c.what}: "{c.detail}"'
    if c.what in ("moved", "group renamed"):
        return f'{c.what}: "{c.question}" -> "{c.detail}"'
    return f"{c.what}: {c.detail}".strip(": ")


def _prompt(job: ListJob, overview: str, history: str, message: str, steps: List[dict], brief: str) -> str:
    return (f"THE JOB: {job.client}'s category list.\n\n" +
            (f"THE CLIENT'S BRIEF (read it first):\n{brief}\n\n" if brief.strip() else "") +
            f"THE LIST (number | group | description):\n{overview}\n\n"
            f"THE CONVERSATION SO FAR:\n{history or '(none)'}\n\nTHE TEAM'S NEW MESSAGE:\n{message}\n\n"
            f"YOUR STEPS FOR THIS MESSAGE:\n{_steps(steps)}\n\nYour next step, as JSON.")


def start(session: ListSession, job: ListJob, items: List[Draft], remembered: Sequence[Comment] = ()) -> int:
    """The first version: the client's draft list as read, its numbers as written."""
    groups = len({d.group for d in items if d.group})
    note = (f"List started from the client's draft {job.file.replace('uploads/', '')}"
            f"{' (' + ' + '.join(job.tabs) + ')' if job.tabs else ''}: {len(items)} categories"
            f"{f' in {groups} groups' if groups else ''}, as written.")
    if remembered:
        note += f" Kept from earlier work about lists: {len(remembered)}; ask me to apply any of them."
    return session.start_with(asdict(job), {"items": [asdict(d) for d in items]}, note)


def turn(session: ListSession, llm, text: str, lists: Sequence[dict], author: str = "",
         progress: Callable[[str], None] = lambda m: None, remembered: Sequence[Comment] = (),
         web: Optional[Callable[[str], tuple]] = None, brief: str = "") -> dict:
    """One message from the team about the list: the agent's steps, the changes, the reply."""
    job = session.list_job()
    items = session.items()
    history = _history(session.messages())
    asked = session.add({"role": "team", "text": text, "author": author, "version": session.state()["version"]})
    message = Comment(text, said_by=author or "team", client=job.client, job=job.id, kind="specific", about="list",
                      id=asked["id"], origin="conversation")
    changes: List[Change] = []
    tools = ListTools(job, items, lists, message, changes, remembered,
                      web if web is not None else web_search(llm, job.client))
    reply, steps = loop(session, llm, SYSTEM,
                        lambda done: _prompt(job, tools.tool_overview(), history, text, done, brief),
                        tools.run, job.client, asked, progress)
    version = session.state()["version"]
    if changes:
        before = {id(d): d.id for d in tools.items}
        items = renumber(regroup(tools.items))
        now = {before[id(d)]: d.id for d in items}     # the numbers the team will see
        for c in changes:
            if c.sheet:
                c.sheet = now.get(c.sheet, f"was {c.sheet}")
        version = session.save_items(items)
    said = session.add({"role": "agent", "text": reply or "(no reply)", "version": version,
                        "changes": [asdict(c) for c in changes], "steps": steps, "notes": [], "answers": asked["id"]})
    return {"reply": said["text"], "version": version, "changes": len(changes),
            "sheets": len({c.sheet for c in changes if c.sheet}), "steps": len(steps), "message": asked["id"]}
