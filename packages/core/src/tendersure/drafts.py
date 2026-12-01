"""Reading a client's draft category list (spec 18 A-C): one tab or several read as one draft,
group headings, numbered rows, sub-category lines, and the requirement columns a draft may carry
(licence, HR, technical, Individual Consultant). It reads what the client wrote and decides nothing:
the body of TenderSure (spec 22 A).
"""

import csv
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple, Union

import openpyxl

from .schema import INDIVIDUAL


_SMALL = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with", "etc",
          "per", "via", "into", "including", "e.g.", "i.e."}


_NUMBER_HEAD = re.compile(r"^(no\.?|#|s/?n|s\.\s*no\.?|sr\.?\s*no\.?|serial(\s*(no\.?|number|#))?|ref(erence)?|code|"
                          r"category code|cat\.? no\.?)$", re.I)


# a description column's header; NRC instead puts the group's name there ("Prequalification for Supply of Goods")
_DESC_HEAD = re.compile(r"description|cat[ae]gor|\bitems?\b", re.I)


@dataclass
class Draft:
    id: str                         # the draft's own number, or "r<row>" when it has none
    description: str
    group: Optional[str] = None
    # What the client's draft states beyond the description (spec 07 R1), in its own columns
    sub_categories: List[str] = field(default_factory=list)
    licence: List[str] = field(default_factory=list)      # e.g. "min G5/BC5 or above"
    hr: List[str] = field(default_factory=list)           # key staff, e.g. "Site engineer/Residential Engineer"
    technical: List[str] = field(default_factory=list)    # e.g. "MAF/DAF", "(Mixer, Pick up, Dump Truck)"
    individual: bool = False        # the row says Individual Consultants may apply
    notes: List[str] = field(default_factory=list)        # questions for the client found while reading
    codes: List[str] = field(default_factory=list)        # the platform's codes for it, e.g. QED "G0028"


def _number(text) -> Optional[str]:
    """'52' -> '52'; 'NRC/2026-27/014' -> '14'; text without a number -> None."""
    m = re.search(r"(\d+)\s*$", str(text or "").strip())
    return str(int(m.group(1))) if m else None


def _is_group_label(text: str) -> bool:
    """Capitals, small joining words aside: "ENGINEERING EQUIPMENTS and MATERIAL"."""
    letters = [c for w in text.split() if w.lower().strip(",.&()") not in _SMALL for c in w if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def _header(ws) -> Tuple[int, int, int]:
    """(header row, number column, description column)."""
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 30)):
        cells = [c for c in row if c.value not in (None, "")]
        for i, c in enumerate(cells):
            if _NUMBER_HEAD.match(str(c.value).strip()):
                rest = cells[i + 1:]
                desc = next((d for d in rest if re.search("description", str(d.value), re.I)), None) \
                    or next((d for d in rest if _DESC_HEAD.search(str(d.value))
                             and not _NUMBER_HEAD.match(str(d.value).strip())), None) \
                    or (rest[0] if rest else None)
                if desc is not None:
                    return c.row, c.column, desc.column
    raise ValueError("no header row with a number column (No, #, Ref, Code) found")


# the optional columns a draft may add, by their header (spec 07 R1)
_EXTRA_HEADS = {"sub_categories": re.compile(r"^sub[\s-]*categor", re.I),
                "licence": re.compile(r"contractor\s*level|licen[cs]e|grade|registration", re.I),
                "hr": re.compile(r"^(hr\b|human\s*resource|key\s*staff|personnel)", re.I),
                "technical": re.compile(r"technical|equipment", re.I),
                "codes": re.compile(r"\bcodes?\b", re.I)}


_INDIVIDUAL = re.compile(r"individual\s+consultant", re.I)


_DOCUMENT = re.compile(r"certific|licen[cs]e|permit|registration", re.I)


_YEARS = re.compile(r"^(min(imum)?\.?|at\s+least)?\s*\d+\+?\s*(years?|yrs?)\b", re.I)


def split_items(text) -> List[str]:
    """A requirement cell as items (spec 07 R2): split on commas, semicolons
    and line breaks; a slash keeps alternatives together ("Site
    engineer/Residential Engineer"); "minimum 5 years" stays with the item it
    follows; a list in brackets is one item, "(Mixer, Pick up, Dump Truck)",
    closed when the client left it open."""
    pieces, buf, depth = [], "", 0
    for ch in str(text or ""):
        depth += (ch == "(") - (ch == ")" and depth > 0)
        if ch in ",;\n" and depth == 0:
            pieces.append(buf)
            buf = ""
        else:
            buf += ch
    pieces.append(buf)
    items = []
    for x in pieces:
        x = re.sub(r"\s*/\s*", "/", " ".join(x.split())).strip(" .")
        if not x:
            continue
        if x.startswith("("):
            x = "(" + x.strip("() ") + ")"
        if items and _YEARS.match(x):
            items[-1] += f" {x}"
        else:
            items.append(x)
    return items


def _extra_columns(ws, head: int, taken: Tuple[int, ...]) -> Dict[str, int]:
    out = {}
    for c in ws[head]:
        label = " ".join(str(c.value or "").split())
        if not label or c.column in taken:
            continue
        for name, pattern in _EXTRA_HEADS.items():
            if name not in out and pattern.search(label):
                out[name] = c.column
                break
    return out


def _add_extras(d: Draft, cells: Dict[str, str], row_text: str):
    """One row's requirement cells onto its category: the category's own row,
    or a continuation row under it (no number, no description)."""
    sub = " ".join(cells.get("sub_categories", "").split())
    if sub and _DOCUMENT.search(sub):
        d.licence.append(sub)
        d.notes.append(f"'{sub}' is in the sub-category column; it is asked as a licence document. Right?")
    elif sub:
        d.sub_categories.append(sub)
    for name in ("licence", "hr", "technical"):
        getattr(d, name).extend(split_items(cells.get(name)))
    d.codes.extend(c for c in re.split(r"[\s,;/]+", cells.get("codes", "")) if c)
    d.individual = d.individual or bool(_INDIVIDUAL.search(row_text))
    for name in ("sub_categories", "licence", "hr", "technical", "notes", "codes"):
        setattr(d, name, list(dict.fromkeys(getattr(d, name))))


def _csv_draft(i: int, d: dict) -> Draft:
    parts = lambda name: [x.strip() for x in (d.get(name) or "").split("|") if x.strip()]
    return Draft(str(d.get("number") or f"r{i + 2}"), d["description"].strip(), d.get("group") or None,
                 parts("sub_categories"), parts("licence"), parts("hr"), parts("technical"),
                 INDIVIDUAL in (d.get("applies_to") or ""))


UNPLACED = "No number in the draft: a category, or part of the one above?"


_BULLET = re.compile(r"^[-‐-―•·▪●*]\s*")


# what a category's wording starts with; a short row starting otherwise, above a numbered row, is a group
_PROCUREMENT = re.compile(r"^(supply|supplies|provision|provide|hire|hiring|rent|rental|repairs?|maintenance|"
                          r"construction|design|installation|install|delivery|printing|production|purchase)\b", re.I)


_TAB_LEAD = re.compile(r"^(category|catagory|categories|catagories)(\s+list)?\s+(for|of)\s+", re.I)


_HEADING_WORDS = 3


def tab_group(name: str) -> str:
    """A tab's name as the group of the rows above its first group row:
    'Catagory for Goods and services' -> 'Goods and Services'."""
    return title_case(_TAB_LEAD.sub("", " ".join(name.split())))


def visible_tabs(wb) -> List[str]:
    return [ws.title for ws in wb.worksheets if ws.sheet_state == "visible"]


def _has_header(ws) -> bool:
    try:
        _header(ws)
        return True
    except ValueError:
        return False


def _read_tab(ws, first_group: Optional[str] = None, prefix: str = "") -> List[Draft]:
    """One tab of a draft list (see read_draft). `prefix` keeps the ids of
    several tabs apart; `first_group` names the rows above the first group row."""
    head, ncol, dcol = _header(ws)
    extra = _extra_columns(ws, head, (ncol, dcol))
    head_label = str(ws.cell(head, ncol).value).strip()
    first = str(ws.cell(head, dcol).value or "").strip()
    group = None if _DESC_HEAD.search(first) else first or None      # NRC: the header names the group
    group = group or first_group
    # stray copies far to the right of the table (Amref) are not part of any row
    last_head = max((c.column for c in ws[head] if c.value not in (None, "")), default=dcol)
    width = max([ncol, dcol, last_head, *extra.values()]) + 5
    rows = []
    for r, values in enumerate(ws.iter_rows(min_row=head + 1, max_col=width, values_only=True), head + 1):
        val = lambda col: values[col - 1] if col - 1 < len(values) else None
        rows.append((r, str(val(ncol) or "").strip(), " ".join(str(val(dcol) or "").split()),
                     {name: str(val(c) or "").strip() for name, c in extra.items()},
                     " ".join(str(v) for i, v in enumerate(values, 1) if v not in (None, "") and i != dcol)))
    numbered = any(_number(num) for _, num, _, _, _ in rows)
    out, seen, last = [], Counter(), None              # last: what the previous row was (category, sub, group)
    for k, (r, num_cell, desc, cells, row_text) in enumerate(rows):
        if num_cell == head_label:                     # a repeated header row naming the next group
            group, last = desc or group, "group"
            continue
        number = _number(num_cell)
        if not number:
            label = desc or num_cell
            if not label and out and (any(cells.values()) or _INDIVIDUAL.search(row_text)):
                _add_extras(out[-1], cells, row_text)           # a continuation row of the category above
                continue
            if not label:
                continue
            nxt = next((x for x in rows[k + 1:] if x[1] or x[2]), None)
            next_bullet = bool(nxt and not _number(nxt[1]) and _BULLET.match(nxt[2]))
            if desc and out and last in ("category", "sub") and (_BULLET.match(desc) or next_bullet):
                sub = _BULLET.sub("", desc).strip()                # a sub-category line (spec 18 C)
                if sub and sub not in out[-1].sub_categories:
                    out[-1].sub_categories.append(sub)
                last = "sub"
                continue
            heading = len(label.split()) <= _HEADING_WORDS and not _PROCUREMENT.match(label) \
                and bool(nxt and _number(nxt[1]))
            if not desc or _is_group_label(label) or heading:
                group, last = label.strip(), "group"
                continue
        seen[number] += 1
        out.append(Draft(prefix + (number if number and seen[number] == 1 else f"r{r}"), desc, group))
        if not number and numbered:
            out[-1].notes.append(UNPLACED)
        _add_extras(out[-1], cells, row_text)
        last = "category"
    return out


def read_draft(path: str, sheet: Union[str, Sequence[str], None] = None) -> List[Draft]:
    """A draft list as clients write it: a number column, a description
    column, and group rows (capitalised text without a number, in either
    column, merged or not, or a short heading above a numbered row);
    sub-category lines under a category; optionally sub-categories, licence,
    HR and technical columns, filled on the category's row or on rows under
    it (spec 07). A CSV categories table works too.

    `sheet`: one tab, or several read as one draft (spec 18 B: ids carry the
    tab's position, "2-7"; rows above a tab's first group row are grouped
    under the tab's name). With none, the first visible tab that has a list.
    Hidden tabs are never read."""
    if path.lower().endswith(".csv"):
        with open(path, newline="") as fh:
            return [_csv_draft(i, d) for i, d in enumerate(csv.DictReader(fh))]
    wb = openpyxl.load_workbook(path, data_only=True)
    names = [sheet] if isinstance(sheet, str) else [s for s in sheet or [] if s]
    if not names:
        ws = next((ws for ws in wb.worksheets if ws.sheet_state == "visible" and _has_header(ws)), None)
        if ws is None:
            raise ValueError("no header row with a number column (No, #, Serial, Ref, Code) found")
        return _read_tab(ws)
    for n in names:
        if wb[n].sheet_state != "visible":
            raise ValueError(f"tab '{n}' is hidden")
    if len(names) == 1:
        return _read_tab(wb[names[0]])
    return [d for k, n in enumerate(names, 1) for d in _read_tab(wb[n], tab_group(n), f"{k}-")]


_ABBREVIATIONS = {"i.e.", "e.g.", "etc.", "etc", "i.e", "e.g"}


def title_case(text: str) -> str:
    """Title Case as the final lists write it: small words lower-case after the
    first, words already in capitals (ICT, CCTV, WASH) or with a capital inside
    (TVs) kept, parts joined by a hyphen or a slash each capitalised."""
    out = []
    for i, word in enumerate(text.split()):
        lead = re.match(r"^[(\"']*", word).group()
        core = word[len(lead):]
        if not core or any(ch.isdigit() for ch in core) or (len(core) > 1 and core.isupper()) \
                or any(ch.isupper() for ch in core[1:]):           # TVs, eGovernment: written as meant
            out.append(word)
        elif i and core.lower().rstrip(",;:)") in _ABBREVIATIONS:        # spec 19 E, in brackets too
            out.append(lead + core.lower())
        elif i and not lead and core.lower().strip(".,;:)") in _SMALL:
            out.append(core.lower())
        else:
            out.append(lead + "/".join("-".join(p[:1].upper() + p[1:] for p in part.split("-"))
                                       for part in core.split("/")))           # Can/Pail, Fare-Based
    return " ".join(out)


def write_list(items: Sequence[Draft], path: str, title: str = "") -> str:
    """A category list as clients receive it: a numbered table under group headings, each category with its
    sub-categories (one per line) and the platform's codes, if any."""
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Categories"
    if title:
        ws.append([title])
        ws.cell(1, 1).font = Font(bold=True, size=12)
        ws.append([])
    codes = any(d.codes for d in items)
    ws.append(["#", "Category Description", "Sub-Category"] + (["Codes"] if codes else []))
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    group = object()
    for d in items:
        if d.group != group:
            group = d.group
            if group:
                ws.append(["", group])
                ws.cell(ws.max_row, 2).font = Font(bold=True)
                for col in range(1, 4 + codes):
                    ws.cell(ws.max_row, col).fill = PatternFill("solid", fgColor="E7E6E6")
        ws.append([int(d.id) if str(d.id).isdigit() else d.id, d.description, "\n".join(d.sub_categories)]
                  + ([", ".join(d.codes)] if codes else []))
        for col in (2, 3):
            ws.cell(ws.max_row, col).alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 70
    ws.column_dimensions["C"].width = 50
    wb.save(path)
    return path
