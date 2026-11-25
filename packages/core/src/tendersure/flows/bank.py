"""What the bank holds, and keeping its records right (spec 22 A2): each workbook's and list's source,
each client's record, the category lists, and the grades. Ingesting workbooks is in flows/ingest.py."""

import os
from typing import List, Optional, Sequence

from .. import trust
from ..store import LIST_STANDINGS, STANDINGS, BankStore, ClientRecord, Source, client_records
from .common import FlowError
from .drafts import read_draft

__all__ = ["STANDINGS", "LIST_STANDINGS", "Source", "ClientRecord", "bank_contents", "set_workbook_source",
           "set_client", "add_list", "list_items", "set_list_source", "remove_list", "regrade", "reread"]


def _store(bank: Optional[str]) -> BankStore:
    from ..paths import current
    path = bank or current().bank
    if not os.path.exists(path):
        raise FlowError(f"no bank at {path}\n  add workbooks first: tendersure ingest \"<folder>\" --standing past")
    return BankStore(path)


def bank_contents(bank: Optional[str] = None) -> List[dict]:
    """By client: its record, its workbooks (source, each sheet with its grade) and its category lists."""
    from ..paths import current
    if not os.path.exists(bank or current().bank):
        return []
    return BankStore(bank).contents()


def regrade(bank: Optional[str] = None) -> int:
    """Grade every sheet again (a standing decides which of two near-identical sheets is kept)."""
    store = _store(bank)
    sheets = store.load_sheets()
    store.save_grades(trust.grade(sheets))
    return len(sheets)


def reread(bank: Optional[str] = None) -> int:
    """Read every workbook again from the bytes the bank keeps, then grade again."""
    store = _store(bank)
    n = store.reread()
    store.save_grades(trust.grade(store.load_sheets()))
    return n


def set_workbook_source(file_hash: str, standing: Optional[str] = None, round: Optional[str] = None,
                        date: Optional[str] = None, note: Optional[str] = None, bank: Optional[str] = None):
    store = _store(bank)
    try:
        store.set_source(file_hash, standing, round, date, note)
    except KeyError:
        raise FlowError(f"no workbook {file_hash} in the bank")
    except ValueError as e:
        raise FlowError(str(e))
    if standing is not None:
        regrade(bank)


def set_client(code: str, name: str = "", aliases: Sequence[str] = (), country: Optional[str] = None,
               bank: Optional[str] = None) -> ClientRecord:
    """A client's record: its full name and the other names it is written by. Privacy hides every one of
    them in model calls, and the check flags them in another client's workbook."""
    from ..paths import current
    store = BankStore(bank or current().bank)
    rec = ClientRecord(code, name, list(aliases), country)
    try:
        store.set_client(rec)
    except ValueError as e:
        raise FlowError(str(e))
    return next(r for r in client_records(store.path) if r.code == code.strip().upper())


def add_list(path: str, source: Source, tabs: Optional[Sequence[str]] = None, name: Optional[str] = None,
             bank: Optional[str] = None) -> dict:
    """Store a category list from a workbook (or CSV) as written: `tabs` read as one list (none: the first
    tab with a list). `source.client` and `source.standing` are required."""
    from ..paths import current
    try:
        source.check(LIST_STANDINGS)
    except ValueError as e:
        raise FlowError(str(e))
    if not source.client:
        raise FlowError("a category list needs its client")
    items = read_draft(path, list(tabs or []) or None)
    with open(path, "rb") as fh:
        content = fh.read()
    store = BankStore(bank or current().bank)
    lid = store.add_list(name or os.path.basename(path), content, list(tabs or []), items, source)
    return {"id": lid, "categories": len(items),
            "groups": list(dict.fromkeys(d.group for d in items if d.group))}


def list_items(list_id: int, bank: Optional[str] = None) -> List[dict]:
    try:
        return _store(bank).list_items(list_id)
    except KeyError:
        raise FlowError(f"no category list {list_id} in the bank")


def set_list_source(list_id: int, standing: Optional[str] = None, round: Optional[str] = None,
                    date: Optional[str] = None, note: Optional[str] = None, bank: Optional[str] = None):
    try:
        _store(bank).set_list_source(list_id, standing, round, date, note)
    except KeyError:
        raise FlowError(f"no category list {list_id} in the bank")
    except ValueError as e:
        raise FlowError(str(e))


def remove_list(list_id: int, bank: Optional[str] = None):
    try:
        _store(bank).remove_list(list_id)
    except KeyError:
        raise FlowError(f"no category list {list_id} in the bank")
