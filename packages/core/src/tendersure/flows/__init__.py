"""tendersure.flows: the steps every app runs, and the only part of core the apps may import.

Each step takes plain inputs, reports through the `tendersure` logger and returns a result; it never
prints and never exits. Since spec 22 B these are the body's steps only: the bank (its workbooks, category
lists and client records, each with its source: spec 22 A2), reading a client's files, and checking a
workbook. Building criteria and shaping a category list return with the new
brain (spec 22 D).
"""

from ..categories import Category
from ..drafts import Draft
from ..llm import LLMError
from ..paths import Paths, current, use
from ..previous import Previous
from ..privacy import PrivacyError
from .categories import CategoriesResult, ENGINES, extract as extract_categories
from .agent import (agent_draft_tabs, agent_export, agent_message, agent_sheet, agent_start, agent_state, agent_undo,
                    list_approve, list_message, list_start, list_state, list_undo, list_version)
from .check import CheckResult, check, preview_sheet
from .comments import (KINDS, Comment, Pin, add_comment, change_comment, comments_for_job, import_comments,
                       list_comments, remove_comment)
from .common import FlowError, Model, ModelStatus, load_corpus, load_source, log, model_status
from .drafts import draft_tabs, read_draft, read_previous
from .bank import (LIST_STANDINGS, STANDINGS, ClientRecord, Source, add_list, bank_contents, list_items, regrade,
                   remove_list, reread, set_client, set_list_source, set_workbook_source)
from .ingest import BankStatus, IngestResult, bank_status, ingest

__all__ = [
    "FlowError", "Model", "ModelStatus", "model_status", "load_corpus", "load_source", "log",
    "Paths", "current", "use", "LLMError", "PrivacyError",
    "Category", "Draft", "Previous",
    "ingest", "bank_status", "IngestResult", "BankStatus",
    "STANDINGS", "LIST_STANDINGS", "Source", "ClientRecord", "bank_contents", "set_workbook_source", "set_client",
    "add_list", "list_items", "set_list_source", "remove_list", "regrade", "reread",
    "extract_categories", "CategoriesResult", "ENGINES",
    "draft_tabs", "read_draft", "read_previous",
    "check", "CheckResult", "preview_sheet",
    "agent_state", "agent_draft_tabs", "agent_start", "agent_message", "agent_undo", "agent_sheet", "agent_export",
    "list_state", "list_start", "list_message", "list_undo", "list_approve", "list_version",
    "KINDS", "Comment", "Pin", "add_comment", "list_comments", "change_comment", "remove_comment",
    "import_comments", "comments_for_job",
]
