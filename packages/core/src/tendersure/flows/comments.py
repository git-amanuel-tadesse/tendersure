"""Comments stored as content (spec 22 D2): add, list, change, switch on or off, import a client's rounds."""

from dataclasses import asdict
from typing import List, Optional

from ..brain.comments import ABOUT, KINDS, Comment, CommentStore, Pin, read_jsonl
from .common import FlowError

__all__ = ["KINDS", "Comment", "Pin", "add_comment", "list_comments", "change_comment", "remove_comment",
           "import_comments", "comments_for_job"]


def _store(bank: Optional[str]) -> CommentStore:
    return CommentStore(bank)


def add_comment(comment: Comment, bank: Optional[str] = None) -> Comment:
    try:
        return _store(bank).add(comment)
    except ValueError as e:
        raise FlowError(str(e))


def list_comments(client: Optional[str] = None, bank: Optional[str] = None) -> List[Comment]:
    """Every comment, or those for one client plus the ones for every client."""
    cs = _store(bank).all()
    if client:
        cs = [c for c in cs if c.client in (None, client.upper())]
    return cs


def comments_for_job(client: Optional[str], job: Optional[str], bank: Optional[str] = None,
                     about: str = "criteria") -> List[Comment]:
    return _store(bank).for_job(client, job, about)


def change_comment(cid: str, bank: Optional[str] = None, **changes) -> Comment:
    try:
        return _store(bank).update(cid, **changes)
    except KeyError:
        raise FlowError(f"no comment {cid}")
    except ValueError as e:
        raise FlowError(str(e))


def remove_comment(cid: str, bank: Optional[str] = None):
    try:
        _store(bank).remove(cid)
    except KeyError:
        raise FlowError(f"no comment {cid}")


def import_comments(path: str, bank: Optional[str] = None) -> int:
    """Comments typed once in a file, one JSON object per line (see brain.comments.read_jsonl)."""
    try:
        comments = read_jsonl(path)
    except (ValueError, OSError) as e:
        raise FlowError(str(e))
    return _store(bank).add_many(comments)
