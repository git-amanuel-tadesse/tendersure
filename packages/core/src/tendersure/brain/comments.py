"""Comments stored as content (spec 22 D, step 2).

A comment is what someone asked for, kept in their words: never turned into code or a rule. Each build
applies the comments that are on and whose context matches, through the body's abilities, and reports
where each one landed. A comment holds:
  - its words, as said;
  - who said it (the client, or a team member) and who typed it, and when;
  - its context: a client (none: every client, as the team's template rules), and for a specific
    comment, the job it belongs to;
  - where it points, when the team clicked a sheet or a question: pinned by the sheet's code and the
    question's wording, never by a row number (rows move when sheets are edited);
  - pattern (it reaches every matching place, and is offered to later jobs) or specific (the place it
    points at, this job only);
  - on or off, and the round it came from ("Version 2");
  - what it is about: the criteria workbook, the category list, or both.

Comments live in the bank file (table `comments`): they are client data, never in git.
"""

import json
import os
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Iterable, List, Optional

from ..paths import current

KINDS = ("pattern", "specific")
ABOUT = ("criteria", "list", "")          # "": both

SCHEMA = """
CREATE TABLE IF NOT EXISTS comments (
    id TEXT PRIMARY KEY, text TEXT NOT NULL, said_by TEXT, written_by TEXT, said_at TEXT, added_at TEXT,
    client TEXT, job TEXT, pin TEXT, kind TEXT, is_on INTEGER, origin TEXT, note TEXT, position INTEGER,
    about TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS comments_client ON comments(client);
"""


@dataclass
class Pin:
    """A place the team clicked: a sheet by its code, and optionally a question by its wording."""
    sheet: str
    question: Optional[str] = None


@dataclass
class Comment:
    text: str
    said_by: str = "team"                 # the client (its code) or a team member
    written_by: str = ""                  # who typed it in
    said_at: Optional[str] = None         # when it was said (YYYY-MM-DD, as known)
    client: Optional[str] = None          # none: every client (the team's template rules)
    job: Optional[str] = None             # a specific comment's job (exercise id)
    pin: Optional[Pin] = None
    kind: str = "pattern"
    on: bool = True
    origin: str = ""                      # the round or document it came from, e.g. "Version 2"
    note: str = ""                        # the team's note on it (e.g. "the screenshot it showed is missing")
    about: str = ""                       # criteria | list | "" (both)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    added_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))

    def check(self) -> "Comment":
        self.text = self.text.strip()
        if not self.text:
            raise ValueError("a comment needs its words")
        if self.kind not in KINDS:
            raise ValueError(f"kind '{self.kind}': pattern or specific")
        if self.about not in ABOUT:
            raise ValueError(f"about '{self.about}': criteria, list, or empty for both")
        if self.kind == "specific" and not self.job:
            raise ValueError("a specific comment belongs to one job: give the job")
        if self.client:
            self.client = self.client.strip().upper()
        return self


class CommentStore:
    def __init__(self, path: Optional[str] = None):
        self.path = path or current().bank
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)
        if "about" not in {r[1] for r in self.db.execute("PRAGMA table_info(comments)")}:
            self.db.execute("ALTER TABLE comments ADD COLUMN about TEXT DEFAULT ''")
            self.db.commit()

    def add(self, c: Comment) -> Comment:
        c.check()
        n = self.db.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM comments").fetchone()[0]
        self.db.execute(f"INSERT INTO comments ({_COLS}, position) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (c.id, c.text, c.said_by, c.written_by, c.said_at, c.added_at, c.client, c.job,
                         json.dumps(asdict(c.pin)) if c.pin else None, c.kind, int(c.on), c.origin, c.note,
                         c.about, n))
        self.db.commit()
        return c

    def add_many(self, comments: Iterable[Comment]) -> int:
        n = 0
        for c in comments:
            self.add(c)
            n += 1
        return n

    def get(self, cid: str) -> Comment:
        row = self.db.execute(f"SELECT {_COLS} FROM comments WHERE id=?", (cid,)).fetchone()
        if not row:
            raise KeyError(cid)
        return _comment(row)

    def update(self, cid: str, **changes) -> Comment:
        """Change a comment's words, context or state; its id and when it was added stay."""
        c = self.get(cid)
        for k, v in changes.items():
            if v is not None:
                if not hasattr(c, k) or k in ("id", "added_at"):
                    raise ValueError(f"a comment has no field '{k}' to change")
                setattr(c, k, Pin(**v) if k == "pin" and isinstance(v, dict) else v)
        c.check()
        self.db.execute("UPDATE comments SET text=?, said_by=?, written_by=?, said_at=?, client=?, job=?, pin=?, "
                        "kind=?, is_on=?, origin=?, note=?, about=? WHERE id=?",
                        (c.text, c.said_by, c.written_by, c.said_at, c.client, c.job,
                         json.dumps(asdict(c.pin)) if c.pin else None, c.kind, int(c.on), c.origin, c.note,
                         c.about, cid))
        self.db.commit()
        return c

    def remove(self, cid: str):
        """Delete a comment typed by mistake. A comment that no longer applies is switched off instead."""
        self.get(cid)
        self.db.execute("DELETE FROM comments WHERE id=?", (cid,))
        self.db.commit()

    def all(self) -> List[Comment]:
        return [_comment(r) for r in self.db.execute(f"SELECT {_COLS} FROM comments ORDER BY position")]

    def for_job(self, client: Optional[str], job: Optional[str], about: str = "criteria") -> List[Comment]:
        """What a build applies: the comments that are on, about this deliverable (or both), for every
        client or for this client, and the specific ones of this job - in the order they were added."""
        client = (client or "").upper()
        return [c for c in self.all() if c.on and (c.client in (None, "", client)) and
                (c.kind == "pattern" or c.job == job) and c.about in ("", about)]


_COLS = "id, text, said_by, written_by, said_at, added_at, client, job, pin, kind, is_on, origin, note, about"


def _comment(row) -> Comment:
    cid, text, said_by, written_by, said_at, added_at, client, job, pin, kind, on, origin, note, about = row
    return Comment(text=text, said_by=said_by or "", written_by=written_by or "", said_at=said_at,
                   client=client or None, job=job or None, pin=Pin(**json.loads(pin)) if pin else None,
                   kind=kind, on=bool(on), origin=origin or "", note=note or "", about=about or "", id=cid,
                   added_at=added_at)


def read_jsonl(path: str) -> List[Comment]:
    """Comments written one per line as JSON (the team's words with their context), e.g. a client's
    rounds of feedback typed in once. Unknown fields are refused, so a typo is not silently lost."""
    out = []
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            d = json.loads(line)
            if isinstance(d.get("pin"), dict):
                d["pin"] = Pin(**d["pin"])
            try:
                out.append(Comment(**d).check())
            except TypeError as e:
                raise ValueError(f"{os.path.basename(path)} line {i}: {e}")
    return out
