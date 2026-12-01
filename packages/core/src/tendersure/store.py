"""The bank: all past work, with sources (spec 22 A2), in one local SQLite file.

What it holds
  - criteria workbooks: every sheet and question as written, and each workbook's bytes (the writer
    copies the client's own styling from them, so the bank alone is enough to build a file);
  - category lists: a client's draft as written, the team's approved list, past lists;
  - client records: each client's code and the names it is written by (privacy hides them all).

Every workbook and list carries its source: whose it is, the round it belongs to, its date, and its
standing - approved (the team's final), generated (our output, not yet approved), past (work from
before the tool) or, for a list, draft (the client's draft as written). A sheet carries its workbook's
source, its country (from its code) and its group (from the client's approved list), and its grade.

`ingest_folder` adds workbooks once: a workbook already in the bank (same content) is skipped; one
whose content changed at the same path replaces its earlier version. `ingest_bank` brings the
workbooks of another bank file (a backup) back in. The build reads only from the bank, never the
original folder.

Tables
  files       one row per workbook version (hash, name, path, bytes, when, source)
  sheets      one row per criteria sheet (client, code, description, country, grade...)
  rows        the questions, one row each, all fields kept
  structural  subtotal / total rows
  clients     one record per client: code, full name, other names, country
  lists       one row per category list (client, source, file bytes, the tabs read)
  list_items  its categories, one row each (number, description, group, all fields kept)

The bank is plain SQLite: inspect it with any SQLite tool. It holds client data, so it is git-ignored.
"""

import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import time
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, Optional

import openpyxl

from .parser import Row, Sheet, StructuralRow, parse_workbook
from .paths import current
from .schema import COUNTRY_CODES

STANDINGS = ("approved", "generated", "past")              # a workbook's
LIST_STANDINGS = ("draft", "approved", "generated", "past")  # a category list's

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    hash TEXT PRIMARY KEY, name TEXT, path TEXT, size INTEGER,
    ingested_at TEXT, superseded INTEGER DEFAULT 0, content BLOB);
CREATE TABLE IF NOT EXISTS sheets (
    name TEXT PRIMARY KEY, file_hash TEXT, source_file TEXT, title TEXT, code TEXT,
    description TEXT, client TEXT, year INTEGER, header_row INTEGER, n_columns INTEGER,
    misplaced_labels TEXT);
CREATE TABLE IF NOT EXISTS rows (
    sheet TEXT, idx INTEGER, section TEXT, criteria TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS structural (
    sheet TEXT, idx INTEGER, excel_row INTEGER, label TEXT,
    marks REAL, system REAL, compliance REAL);
CREATE TABLE IF NOT EXISTS clients (
    code TEXT PRIMARY KEY, name TEXT, aliases TEXT, country TEXT);
CREATE TABLE IF NOT EXISTS lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT, client TEXT, name TEXT, tabs TEXT, file_hash TEXT,
    standing TEXT, round TEXT, work_date TEXT, note TEXT, added_at TEXT, content BLOB);
CREATE TABLE IF NOT EXISTS list_items (
    list_id INTEGER, idx INTEGER, number TEXT, description TEXT, grp TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS rows_sheet ON rows(sheet);
CREATE INDEX IF NOT EXISTS sheets_client ON sheets(client);
CREATE INDEX IF NOT EXISTS items_list ON list_items(list_id);
"""

# Columns added by spec 22 A2; a bank made before it gets them on opening.
_ADDED = {"files": ["standing TEXT", "round TEXT", "work_date TEXT", "note TEXT"],
          "sheets": ["country TEXT", "grade TEXT", "grade_reasons TEXT"]}


@dataclass
class Source:
    """Where a workbook or list comes from. `client` is for a list (a workbook's sheets name theirs)."""
    standing: str
    round: Optional[str] = None         # e.g. "2026" or "2026-2029"
    date: Optional[str] = None          # when the work was done, as known (YYYY-MM-DD or YYYY)
    note: str = ""
    client: Optional[str] = None
    country: Optional[str] = None       # for sheets whose code names no country

    def check(self, allowed=STANDINGS):
        if self.standing not in allowed:
            raise ValueError(f"standing '{self.standing}': use one of {', '.join(allowed)}")
        return self


@dataclass
class ClientRecord:
    code: str
    name: str = ""                      # the full name, e.g. "Ethiopian Red Cross Society"
    aliases: List[str] = field(default_factory=list)   # other ways it is written
    country: Optional[str] = None


def _connect(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for table, cols in _ADDED.items():
        have = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        for col in cols:
            if col.split()[0] not in have:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
    db.commit()
    return db


def client_records(path: Optional[str] = None) -> List[ClientRecord]:
    """The bank's client records, without opening a BankStore (privacy reads them for every model call)."""
    path = path or current().bank
    if not os.path.exists(path):
        return []
    db = sqlite3.connect(path)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='clients'").fetchone():
            return []
        return [ClientRecord(c, n or "", json.loads(a or "[]"), co)
                for c, n, a, co in db.execute("SELECT code, name, aliases, country FROM clients ORDER BY code")]
    finally:
        db.close()


def country_of(code: Optional[str]) -> Optional[str]:
    """'PSI-ET-2026-001' -> 'ET'; a code naming no country -> None."""
    return next((p.upper() for p in re.split(r"[-_ ]", code or "") if p.upper() in COUNTRY_CODES), None)


def category_number(code: Optional[str]) -> Optional[int]:
    """'PSI-ET-2026-046' -> 46: the category a sheet is for (its code's last three digits)."""
    m = re.search(r"(\d{3})\s*$", code or "")
    return int(m.group(1)) if m else None


class BankStore:
    def __init__(self, path: Optional[str] = None):
        self.path = path = path or current().bank
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = _connect(path)
        self._templates: Dict[str, openpyxl.Workbook] = {}

    # --- workbooks ---------------------------------------------------------------

    def ingest_folder(self, folder: str, source: Source, label: Optional[str] = None) -> Dict[str, int]:
        """Add every new or changed workbook under `folder` (subfolders too), with `source`.

        A workbook is known by its path: new content at the same path replaces
        the old. `label` records paths as `<label>/<path inside folder>` instead
        of absolute ones, for a folder that is only a staging copy (an upload):
        uploading the same files again then replaces as a re-ingest does."""
        import glob
        source.check()
        files = sorted(f for f in glob.glob(os.path.join(folder, "**", "*.xlsx"), recursive=True)
                       if not os.path.basename(f).startswith("~$"))
        stats = self._stats(len(files))
        for path in files:
            with open(path, "rb") as fh:
                content = fh.read()
            known_as = "/".join([label] + os.path.relpath(path, folder).split(os.sep)) if label \
                else os.path.abspath(path)
            self._ingest(os.path.basename(path), known_as, content, source, stats)
        self.db.commit()
        return stats

    def ingest_bank(self, other: str, source: Source) -> Dict[str, int]:
        """Bring back the workbooks another bank file holds (e.g. a backup), from the bytes it stored."""
        source.check()
        if not os.path.isfile(other):
            raise FileNotFoundError(other)
        src = sqlite3.connect(other)
        try:
            found = src.execute("SELECT name, path, content FROM files WHERE superseded=0 AND content IS NOT NULL "
                                "ORDER BY rowid").fetchall()
        finally:
            src.close()
        stats = self._stats(len(found))
        for name, path, content in found:
            self._ingest(name, path, content, source, stats)
        self.db.commit()
        return stats

    @staticmethod
    def _stats(n: int) -> Dict[str, int]:
        return {"files": n, "added": 0, "unchanged": 0, "replaced": 0, "sheets_added": 0}

    def _ingest(self, name: str, known_as: str, content: bytes, source: Source, stats: Dict[str, int]):
        h = hashlib.sha1(content).hexdigest()
        if self.db.execute("SELECT 1 FROM files WHERE hash=?", (h,)).fetchone():
            stats["unchanged"] += 1
            return
        for (oh,) in self.db.execute("SELECT hash FROM files WHERE path=? AND superseded=0", (known_as,)).fetchall():
            self._drop_file_sheets(oh)                  # same workbook, new content: replace it
            self.db.execute("UPDATE files SET superseded=1, content=NULL WHERE hash=?", (oh,))
            stats["replaced"] += 1
        sheets = _parse_bytes(name, content)
        self.db.execute("INSERT INTO files (hash, name, path, size, ingested_at, superseded, content, standing, "
                        "round, work_date, note) VALUES (?,?,?,?,?,0,?,?,?,?,?)",
                        (h, name, known_as, len(content), _now(), content, source.standing,
                         source.round, source.date, source.note))
        for s in sheets:
            self._insert_sheet(s, h, source.country)
        stats["added"] += 1
        stats["sheets_added"] += len(sheets)

    def reread(self) -> int:
        """Read every workbook again from its stored bytes (after the reader learned something new),
        keeping its source. Returns the number of sheets read."""
        n = 0
        for h, name in self.db.execute("SELECT hash, name FROM files WHERE superseded=0 AND content IS NOT NULL"
                                       ).fetchall():
            content = self.db.execute("SELECT content FROM files WHERE hash=?", (h,)).fetchone()[0]
            countries = dict(self.db.execute("SELECT code, country FROM sheets WHERE file_hash=?", (h,)).fetchall())
            self._drop_file_sheets(h)
            for s in _parse_bytes(name, content):
                self._insert_sheet(s, h, countries.get(s.code))
                n += 1
        self.db.commit()
        self._templates.clear()
        return n

    def set_source(self, file_hash: str, standing: Optional[str] = None, round: Optional[str] = None,
                   date: Optional[str] = None, note: Optional[str] = None):
        """Correct a workbook's source; None leaves a field as it is."""
        if standing is not None:
            Source(standing).check()
        if not self.db.execute("SELECT 1 FROM files WHERE hash=? AND superseded=0", (file_hash,)).fetchone():
            raise KeyError(file_hash)
        for col, v in (("standing", standing), ("round", round), ("work_date", date), ("note", note)):
            if v is not None:
                self.db.execute(f"UPDATE files SET {col}=? WHERE hash=?", (v or None, file_hash))
        self.db.commit()

    def save_grades(self, grades: Dict[str, object]):
        """Each sheet's grade (trust.grade), kept so the bank page needs no regrading."""
        self.db.executemany("UPDATE sheets SET grade=?, grade_reasons=? WHERE name=?",
                            [(g.tier, json.dumps(g.reasons), n) for n, g in grades.items()])
        self.db.commit()

    def _drop_file_sheets(self, file_hash: str):
        names = [n for (n,) in self.db.execute("SELECT name FROM sheets WHERE file_hash=?", (file_hash,))]
        for n in names:
            self.db.execute("DELETE FROM rows WHERE sheet=?", (n,))
            self.db.execute("DELETE FROM structural WHERE sheet=?", (n,))
        self.db.execute("DELETE FROM sheets WHERE file_hash=?", (file_hash,))

    def _insert_sheet(self, s: Sheet, file_hash: str, country: Optional[str] = None):
        name = s.name
        if self.db.execute("SELECT 1 FROM sheets WHERE name=?", (name,)).fetchone():
            name = f"{s.name} [{os.path.splitext(s.source_file)[0]}]"   # same tab name, another workbook
        m = re.search(r"(20\d\d)", s.code or s.title or "")
        self.db.execute("INSERT INTO sheets (name, file_hash, source_file, title, code, description, client, year, "
                        "header_row, n_columns, misplaced_labels, country) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (name, file_hash, s.source_file, s.title, s.code, s.description, s.client,
                         int(m.group(1)) if m else None, s.header_row, s.n_columns,
                         json.dumps(s.misplaced_labels), country_of(s.code) or country))
        self.db.executemany("INSERT INTO rows VALUES (?,?,?,?,?)",
                            [(name, i, r.section, r.criteria, json.dumps(asdict(r)))
                             for i, r in enumerate(s.rows)])
        self.db.executemany("INSERT INTO structural VALUES (?,?,?,?,?,?,?)",
                            [(name, i, x.excel_row, x.label, x.marks, x.system, x.compliance)
                             for i, x in enumerate(s.structural)])

    # --- category lists ------------------------------------------------------------

    def add_list(self, name: str, content: bytes, tabs: List[str], items: Iterable, source: Source) -> int:
        """Store a category list (drafts.Draft items, read from `tabs` of the file `name`). The same file
        and tabs added again replace the earlier list. Returns the list's id."""
        source.check(LIST_STANDINGS)
        if not source.client:
            raise ValueError("a category list needs its client")
        h = hashlib.sha1(content).hexdigest()
        tabs_json = json.dumps(list(tabs))
        for (old,) in self.db.execute("SELECT id FROM lists WHERE file_hash=? AND tabs=?", (h, tabs_json)).fetchall():
            self._drop_list(old)
        cur = self.db.execute("INSERT INTO lists (client, name, tabs, file_hash, standing, round, work_date, note, "
                              "added_at, content) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (source.client.upper(), name, tabs_json, h, source.standing, source.round,
                               source.date, source.note, _now(), content))
        lid = cur.lastrowid
        self.db.executemany("INSERT INTO list_items VALUES (?,?,?,?,?,?)",
                            [(lid, i, d.id, d.description, d.group, json.dumps(asdict(d)))
                             for i, d in enumerate(items)])
        self.db.commit()
        return lid

    def set_list_source(self, list_id: int, standing: Optional[str] = None, round: Optional[str] = None,
                        date: Optional[str] = None, note: Optional[str] = None):
        if standing is not None:
            Source(standing).check(LIST_STANDINGS)
        if not self.db.execute("SELECT 1 FROM lists WHERE id=?", (list_id,)).fetchone():
            raise KeyError(list_id)
        for col, v in (("standing", standing), ("round", round), ("work_date", date), ("note", note)):
            if v is not None:
                self.db.execute(f"UPDATE lists SET {col}=? WHERE id=?", (v or None, list_id))
        self.db.commit()

    def remove_list(self, list_id: int):
        if not self.db.execute("SELECT 1 FROM lists WHERE id=?", (list_id,)).fetchone():
            raise KeyError(list_id)
        self._drop_list(list_id)
        self.db.commit()

    def _drop_list(self, list_id: int):
        self.db.execute("DELETE FROM list_items WHERE list_id=?", (list_id,))
        self.db.execute("DELETE FROM lists WHERE id=?", (list_id,))

    def list_items(self, list_id: int) -> List[dict]:
        """A list's categories as stored (drafts.Draft fields)."""
        if not self.db.execute("SELECT 1 FROM lists WHERE id=?", (list_id,)).fetchone():
            raise KeyError(list_id)
        return [json.loads(d) for (d,) in
                self.db.execute("SELECT data FROM list_items WHERE list_id=? ORDER BY idx", (list_id,))]

    def _groups(self) -> Dict[str, List[tuple]]:
        """Per client, (round, category number -> group) of each list: approved lists first, the latest
        first within a standing. See _group."""
        out: Dict[str, List[tuple]] = {}
        lists = self.db.execute("SELECT id, client, round FROM lists ORDER BY standing = 'approved' DESC, "
                                "added_at DESC, id DESC").fetchall()
        for lid, client, rnd in lists:
            numbers = {int(n): g for n, g in self.db.execute(
                "SELECT number, grp FROM list_items WHERE list_id=?", (lid,)) if g and n and str(n).isdigit()}
            if numbers:
                out.setdefault(client, []).append((rnd, numbers))
        return out

    @staticmethod
    def _group(groups: Dict[str, List[tuple]], client: Optional[str], round: Optional[str],
               code: Optional[str]) -> Optional[str]:
        """A sheet's group: from its client's list of the same round (category numbers change between
        rounds); a list or a sheet with no round matches any."""
        n = category_number(code)
        for rnd, numbers in groups.get(client or "", []):
            if (not rnd or not round or rnd == round) and n in numbers:
                return numbers[n]
        return None

    # --- clients -----------------------------------------------------------------

    def set_client(self, rec: ClientRecord):
        code = rec.code.strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9]{1,11}", code):
            raise ValueError(f"client code '{rec.code}': letters and digits, 2 to 12, starting with a letter")
        aliases = [a for a in dict.fromkeys(" ".join(a.split()) for a in rec.aliases) if a and a.upper() != code]
        self.db.execute("INSERT OR REPLACE INTO clients VALUES (?,?,?,?)",
                        (code, " ".join(rec.name.split()), json.dumps(aliases), (rec.country or "").upper() or None))
        self.db.commit()

    # --- reading -----------------------------------------------------------------

    def load_sheets(self, client: Optional[str] = None) -> List[Sheet]:
        q = ("SELECT s.name, s.file_hash, s.source_file, s.title, s.code, s.description, s.client, s.header_row, "
             "s.n_columns, s.misplaced_labels, s.country, s.grade, f.standing, f.round FROM sheets s "
             "LEFT JOIN files f ON f.hash = s.file_hash" + (" WHERE s.client=?" if client else "") +
             " ORDER BY s.source_file, s.rowid")
        groups = self._groups()
        countries = {r.code: r.country for r in client_records(self.path) if r.country}
        out = []
        for (name, fh, src, title, code, desc, cl, hdr, ncol, mis, country, grade, standing, rnd) in \
                self.db.execute(q, (client,) if client else ()).fetchall():
            s = Sheet(source_file=src, name=name, title=title, code=code, description=desc, client=cl,
                      header_row=hdr, n_columns=ncol, misplaced_labels=json.loads(mis or "[]"))
            s.source_hash = fh
            suffix = f" [{os.path.splitext(src or '')[0]}]"
            s.tab = name[:-len(suffix)] if name.endswith(suffix) else None    # the worksheet's own name
            # a code naming no country (NRC_2027_28_030): the client's record says where it works
            s.country, s.standing, s.round, s.grade = country or countries.get(cl or ""), standing, rnd, grade
            s.group = self._group(groups, cl, rnd, code)
            s.rows = [Row(**json.loads(d)) for (d,) in
                      self.db.execute("SELECT data FROM rows WHERE sheet=? ORDER BY idx", (name,))]
            s.structural = [StructuralRow(name, xr, lab, mk, sy, co) for (xr, lab, mk, sy, co) in
                            self.db.execute("SELECT excel_row, label, marks, system, compliance "
                                            "FROM structural WHERE sheet=? ORDER BY idx", (name,))]
            out.append(s)
        from .privacy import register_clients
        register_clients(s.client for s in out)      # every client is anonymised in model calls
        return out

    def template(self, sheet: Sheet) -> openpyxl.Workbook:
        """The workbook a sheet came from, for copying its styling."""
        h = getattr(sheet, "source_hash", None)
        if not h:
            return openpyxl.load_workbook(sheet.source_path)
        if h not in self._templates:
            row = self.db.execute("SELECT content FROM files WHERE hash=?", (h,)).fetchone()
            if not row or row[0] is None:
                raise FileNotFoundError(f"the bank has no workbook content for {sheet.name}")
            self._templates[h] = openpyxl.load_workbook(io.BytesIO(row[0]))
        return self._templates[h]

    def contents(self) -> List[dict]:
        """What the bank holds, by client: its record, its workbooks (source, sheets with grades) and its
        category lists (source, size). Cheap: nothing is parsed or graded here."""
        groups = self._groups()
        records = {r.code: r for r in client_records(self.path)}
        clients: Dict[str, dict] = {}

        def entry(code: str) -> dict:
            if code not in clients:
                r = records.get(code, ClientRecord(code))
                clients[code] = {"code": code, "name": r.name, "aliases": r.aliases, "country": r.country,
                                 "workbooks": [], "lists": []}
            return clients[code]

        files = self.db.execute("SELECT hash, name, path, ingested_at, standing, round, work_date, note FROM files "
                                "WHERE superseded=0 ORDER BY ingested_at, rowid").fetchall()
        for h, name, path, added, standing, rnd, wdate, note in files:
            sheets = self.db.execute(
                "SELECT s.name, s.code, s.description, s.client, s.country, s.grade, s.grade_reasons, "
                "(SELECT COUNT(*) FROM rows r WHERE r.sheet = s.name) FROM sheets s WHERE s.file_hash=? "
                "ORDER BY s.rowid", (h,)).fetchall()
            by_client: Dict[str, list] = {}
            for sn, code, desc, cl, country, grade, reasons, n in sheets:
                by_client.setdefault(cl or "", []).append({
                    "name": sn, "code": code, "description": desc, "country": country,
                    "group": self._group(groups, cl, rnd, code),
                    "grade": grade, "reasons": json.loads(reasons or "[]"), "questions": n})
            for cl, ss in (by_client or {"": []}).items():   # a workbook mixing clients shows under each
                entry(cl)["workbooks"].append({
                    "hash": h, "name": name, "path": path, "added": added, "standing": standing,
                    "round": rnd, "date": wdate, "note": note or "", "sheets": ss})
        for lid, cl, name, tabs, standing, rnd, wdate, note, added, n in self.db.execute(
                "SELECT l.id, l.client, l.name, l.tabs, l.standing, l.round, l.work_date, l.note, l.added_at, "
                "(SELECT COUNT(*) FROM list_items i WHERE i.list_id = l.id) FROM lists l ORDER BY l.added_at, l.id"):
            entry(cl)["lists"].append({"id": lid, "name": name, "tabs": json.loads(tabs or "[]"),
                                       "standing": standing, "round": rnd, "date": wdate, "note": note or "",
                                       "added": added, "categories": n})
        for code in records:
            entry(code)
        return sorted(clients.values(), key=lambda c: (c["code"] == "", c["code"]))

    def summary(self) -> Dict[str, int]:
        one = lambda q: self.db.execute(q).fetchone()[0]
        return {"files": one("SELECT COUNT(*) FROM files WHERE superseded=0"),
                "sheets": one("SELECT COUNT(*) FROM sheets"),
                "questions": one("SELECT COUNT(*) FROM rows"),
                "lists": one("SELECT COUNT(*) FROM lists"),
                "clients": one("SELECT COUNT(DISTINCT client) FROM sheets WHERE client IS NOT NULL")}

    def clients(self) -> List[str]:
        return [c for (c,) in self.db.execute(
            "SELECT client FROM sheets WHERE client IS NOT NULL UNION SELECT client FROM lists "
            "UNION SELECT code FROM clients ORDER BY 1")]

    def last_ingest(self) -> Optional[str]:
        return self.db.execute("SELECT MAX(ingested_at) FROM files").fetchone()[0]


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _parse_bytes(name: str, content: bytes) -> List[Sheet]:
    """parse_workbook on bytes: written to a temporary file named as the workbook was."""
    with tempfile.TemporaryDirectory(prefix="bank-") as d:
        p = os.path.join(d, os.path.basename(name) or "workbook.xlsx")
        with open(p, "wb") as fh:
            fh.write(content)
        sheets = parse_workbook(p)
    for s in sheets:
        s.source_path = None            # the temporary file is gone: the bank's bytes are the template
    return sheets
