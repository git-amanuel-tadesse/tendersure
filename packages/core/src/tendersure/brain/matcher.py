"""The matcher (spec 22 D, step 3): for a category to build, the closest past sheets in the bank, each with
one line on why.

It ranks with the body's retriever (wording, the client's group, goods or service), and adds what the bank
knows: only sheets fit to copy (graded clean or correctable), the team's approved work before past work
before our own generated output, and each source's client, country and round in its reason. It names no
client and holds no preference of its own beyond these: which sources to prefer for a job is something the
team asks for, applied by the brain, which may choose another of the candidates.
"""

from dataclasses import dataclass
from typing import Iterable, List, Optional, Tuple

from ..parser import Sheet
from ..similarity import Retriever

USABLE = ("clean", "correctable")
# Small tie-breakers on top of the retriever's score: wording and group decide, standing breaks near-ties.
W_STANDING = {"approved": 0.10, "past": 0.0, "generated": -0.10}


@dataclass
class Want:
    """A category to build: its words, and what the job knows about it."""
    description: str
    group: Optional[str] = None
    client: Optional[str] = None


@dataclass
class Candidate:
    sheet: Sheet
    score: float
    text: float                  # wording alike, 0..1
    why: str                     # one line, for the person reading the draft

    @property
    def name(self) -> str:
        return self.sheet.name


class Matcher:
    def __init__(self, sheets: Iterable[Sheet], leave_out: Iterable[Tuple[str, Optional[str]]] = ()):
        """`sheets`: the bank's. `leave_out`: (client, round) pairs never offered, e.g. the job's own round
        when it is replayed."""
        out = {(c.upper(), r) for c, r in leave_out}
        self.sheets = [s for s in sheets if (s.grade or "clean") in USABLE and s.description
                       and ((s.client or "").upper(), s.round) not in out
                       and ((s.client or "").upper(), None) not in out]
        self.retriever = Retriever(self.sheets, {s.name: s.group for s in self.sheets if s.group})

    def candidates(self, want: Want, k: int = 5, only=None) -> List[Candidate]:
        """The k closest; `only(sheet)` limits them (e.g. to one country)."""
        exclude = {s.name for s in self.sheets if only and not only(s)}
        ranked = self.retriever.rank(want.description, want.client, want.group, exclude=exclude,
                                     k=max(k * 3, 15))
        out = []
        for m in ranked:
            s = m.sheet
            score = m.score + W_STANDING.get(s.standing or "past", 0.0)
            out.append(Candidate(s, score, m.text_score, _why(s, m.text_score, m.reasons)))
        out.sort(key=lambda c: -c.score)
        return out[:k]

    def best(self, want: Want) -> Optional[Candidate]:
        found = self.candidates(want, 1)
        return found[0] if found else None


def _why(s: Sheet, text: float, reasons: List[str]) -> str:
    """'AAA-ET-2026-019 (AAA, approved, round 2026-2029, ET): wording 82% alike; same group GENERAL; same kind goods'"""
    source = ", ".join(x for x in (s.client or "no client", s.standing or "no standing",
                                   f"round {s.round}" if s.round else "", s.country or "") if x)
    extra = [r for r in reasons if not r.startswith("text ")]
    return f"{s.code or s.name} ({source}): wording {round(text * 100)}% alike" + \
        "".join(f"; {r}" for r in extra)
