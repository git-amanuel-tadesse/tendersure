"""What every flow shares: where the sheets come from, which model runs,
and how a flow reports.

A flow reports through the `tendersure` logger (`log.info` for each line a
person should see) and returns a result; it never prints and never exits.
The CLI prints those lines; the API keeps them as a job's progress.
"""

import glob
import logging
import os
from collections import Counter
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from ..parser import Sheet, parse_workbook
from ..paths import current

log = logging.getLogger("tendersure")


class FlowError(Exception):
    """A flow cannot go on: a missing input, an empty bank, nothing to write."""


@dataclass(frozen=True)
class Model:
    """Which model a flow may use.

    `id` None: not chosen, so the AI runs whenever one is configured in .env;
    "" chosen, with the configured default; otherwise a model id. `off`
    turns every model step off."""
    id: Optional[str] = None
    off: bool = False

    @property
    def name(self) -> Optional[str]:
        """The id to hand a model client (None: its default)."""
        return self.id or None

    def wanted(self) -> Tuple[bool, str]:
        """(runs, why not). The AI runs by default whenever a model is configured."""
        if self.off:
            return False, "--no-model given"
        if self.id is not None:
            return True, ""
        from ..llm import load_dotenv
        load_dotenv()
        provider = os.environ.get("TENDERSURE_PROVIDER", "openrouter").lower()
        if provider == "gemini":
            if not os.environ.get("GEMINI_API_KEY"):
                return False, "no GEMINI_API_KEY in .env"
            if os.environ.get("GEMINI_PAID_TIER", "").lower() != "yes":
                return False, "GEMINI_PAID_TIER is not 'yes' (unpaid keys may expose prompts)"
            return True, ""
        if not os.environ.get("OPENROUTER_API_KEY"):
            return False, "no model key in .env (see .env.example)"
        return True, ""


@dataclass(frozen=True)
class ModelStatus:
    """Which model a step would use by default, and whether it runs - never the key."""
    runs: bool
    why_not: str
    provider: str
    model: str


def model_status() -> ModelStatus:
    runs, why_not = Model().wanted()                 # reads .env first
    provider = os.environ.get("TENDERSURE_PROVIDER", "openrouter").lower()
    from ..llm import DEFAULT_GEMINI_MODEL, DEFAULT_MODEL
    model = os.environ.get("TENDERSURE_MODEL") or (DEFAULT_GEMINI_MODEL if provider == "gemini" else DEFAULT_MODEL)
    return ModelStatus(runs, why_not, provider, model)


# --- where the sheets come from ------------------------------------------------

def load_corpus(folder: str, cache: bool = None) -> List[Sheet]:
    """Every workbook under `folder` (subfolders included, e.g. one per year).

    Parsed sheets are cached per file and reused until the file changes, so a
    corpus of years only costs a full parse once.
    """
    if cache is None:
        cache = os.environ.get("TENDERSURE_NO_CACHE") != "1"
    files = sorted(f for f in glob.glob(os.path.join(folder, "**", "*.xlsx"), recursive=True)
                   if not os.path.basename(f).startswith("~$"))
    if not os.path.isdir(folder):
        raise FlowError(f"corpus folder not found: {folder}\n  quote the path if it contains spaces")
    if not files:
        raise FlowError(f"no .xlsx files in {folder}")
    sheets = []
    for f in files:
        sheets.extend(_parse_cached(f) if cache else parse_workbook(f))
    from ..privacy import register_clients
    register_clients(s.client for s in sheets)     # every client is anonymised in model calls
    names = Counter(s.name for s in sheets)
    for s in sheets:                       # the same tab name in two workbooks must stay distinct
        if names[s.name] > 1:
            s.tab, s.name = s.name, f"{s.name} [{os.path.splitext(s.source_file)[0]}]"
    return sheets


def load_source(source: Optional[str], bank: str) -> Tuple[List[Sheet], Optional[Callable]]:
    """Sheets for a flow: from the bank (default), or straight from a folder.

    Returns (sheets, template_loader for the writer)."""
    from ..store import BankStore
    if source and os.path.isdir(source):
        return load_corpus(source), None
    path = source or bank
    if not os.path.exists(path):
        raise FlowError(f"no bank at {path}\n  build it first: tendersure ingest \"<folder of workbooks>\"")
    store = BankStore(path)
    sheets = store.load_sheets()
    if not sheets:
        raise FlowError(f"the bank at {path} is empty; run ingest first")
    return sheets, store.template


def _parse_cached(path: str) -> List[Sheet]:
    import hashlib
    import pickle
    st = os.stat(path)
    key = hashlib.sha1(f"{os.path.abspath(path)}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()
    cached = os.path.join(current().cache, key + ".pkl")
    if os.path.exists(cached):
        try:
            with open(cached, "rb") as fh:
                return pickle.load(fh)
        except Exception:
            pass
    sheets = parse_workbook(path)
    os.makedirs(current().cache, exist_ok=True)
    with open(cached, "wb") as fh:
        pickle.dump(sheets, fh)
    return sheets
