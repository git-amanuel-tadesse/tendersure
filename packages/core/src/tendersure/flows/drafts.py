"""Reading a client's draft list and its previous list (spec 18): what the client wrote, as written.
Part of the body: nothing here decides what the list should become (spec 22).
"""

import os
import zipfile
from typing import List, Optional, Sequence, Union

from openpyxl.utils.exceptions import InvalidFileException

from .. import drafts as rf
from .. import previous as pv
from .common import FlowError


def draft_tabs(path: str) -> List[str]:
    """The visible tabs of a draft workbook (none for a CSV), so a person can pick the ones with the list.
    Hidden tabs are never offered (spec 18 A)."""
    if path.lower().endswith(".csv"):
        return []
    import openpyxl
    try:
        return rf.visible_tabs(openpyxl.load_workbook(path, read_only=True))
    except Exception as e:
        raise FlowError(f"{os.path.basename(path)} is not a readable workbook ({e})")


def _tabs(sheet: Union[str, Sequence[str], None]) -> List[str]:
    return [sheet] if isinstance(sheet, str) else [s for s in sheet or [] if s]


def _where(path: str, sheet) -> str:
    tabs = _tabs(sheet)
    return os.path.basename(path) + (f" / {', '.join(tabs)}" if tabs else "")


def read_draft(path: str, sheet: Union[str, Sequence[str], None] = None) -> List[rf.Draft]:
    """The draft list from one tab, or from several read as one draft (spec 18 B)."""
    try:
        drafts = rf.read_draft(path, sheet)
    except KeyError as e:
        raise FlowError(f"{os.path.basename(path)} has no tab {e}")
    except ValueError as e:
        raise FlowError(f"{_where(path, sheet)}: {e}")
    if not drafts:
        raise FlowError(f"no categories found in {_where(path, sheet)}")
    return drafts


def read_previous(path: str, sheets: Optional[Sequence[str]] = None, label: str = "") -> pv.Previous:
    """The client's previous list (spec 18 D): category names only, never its suppliers."""
    try:
        return pv.read_previous(path, sheets, label)
    except KeyError as e:
        raise FlowError(f"{os.path.basename(path)} has no tab {e}")
    except ValueError as e:
        raise FlowError(f"{_where(path, sheets)}: {e}")
    except (OSError, zipfile.BadZipFile, InvalidFileException) as e:
        raise FlowError(f"{os.path.basename(path)} is not a readable workbook ({e})")
