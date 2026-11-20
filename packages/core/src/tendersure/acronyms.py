"""Acronyms built from a document's Short Name by the team's letter rule (spec 02 G9): initials, with
capitals and numbers kept whole and a closing Certificate/License/Policy/Form dropped after an
abbreviation ("TIN Certificate" -> "TIN"). An ability the brain calls; it decides no name itself
(spec 22 A).
"""



_SMALL = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}

_DOCUMENT_WORDS = {"certificate", "certificates", "license", "licence", "licenses", "policy", "form",
                   "membership", "document", "registration"}


def _is_abbreviation(word: str) -> bool:
    letters = word.replace("/", "").replace("-", "")
    return len(letters) >= 2 and letters.isupper()


def acronym_for(short_name: str) -> str:
    """The team's way of writing an acronym (agreed 2026-10-28), which their
    own sheets follow: the initials of the Short Name's words, small words
    skipped (Tax Compliance Certificate -> TCC); a word already in capitals,
    or a number, stays whole (Structural Engineer CV -> SECV); after such an
    abbreviation closing document words are dropped (TIN Certificate -> TIN,
    SHE Policy -> SHE, IATA Registration Certificate -> IATA); a one-word name gives its first three letters
    (Accounts -> ACC, Reference -> REF)."""
    words = [w.strip("()[],.:") for w in short_name.split()]
    words = [w for w in words if w and w.lower() not in _SMALL]
    while len(words) > 1 and words[-1].lower() in _DOCUMENT_WORDS and any(_is_abbreviation(w) for w in words):
        words = words[:-1]
    if not words:
        return ""
    if len(words) == 1:
        w = words[0]
        return w.split("/")[0] if _is_abbreviation(w) else w[:3].upper()
    return "".join(w.split("/")[0] if _is_abbreviation(w) or w.isdigit() else w[0] for w in words).upper()
