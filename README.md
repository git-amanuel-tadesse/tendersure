# TenderSure criteria toolkit

> **Being rebuilt (spec 22, branch `body-and-brain`).** The body is kept: reading workbooks, drafts and
> notices, the bank, the sheet plan and its marks, writing the upload workbook, checking it, and model
> access with privacy. The old brain (refinement proposals, the comment list, criteria generation, client
> rules, the Decisions review) was deleted on 2026-11-20 and is being rebuilt around drafts from past
> work and client comments stored as content. The last version with the old brain is tagged
> `before-brain-rebuild`.

Parse, validate and bank TenderSure supplier-prequalification criteria sheets,
and generate new sheets for a client's categories in their existing Excel
format.

Read `SPEC.md` first — it carries the domain knowledge derived from 66 real
sheets (column semantics, answer-type codes, corpus statistics, scope
boundary, open questions). Most of it is not recoverable from the code alone.
`specs/` holds the agreed specs from the team's October 2026 feedback (the
21-column template, Eligibility, gate questions, short names, Yes/No rules,
category refinement, the check command, learning from the bank).

## Install

Needs Python 3.11+ and Node 20+ with pnpm.

    make install                    # .venv at the root (core, CLI, API editable) and pnpm install
    source .venv/bin/activate       # puts `tendersure` and `tendersure-api` on the PATH

The repo is a monorepo (spec 06), one folder per party:

| Folder | Party | May use |
|---|---|---|
| `packages/core` | `tendersure`: every rule, the bank, and `tendersure.flows`, the steps every app calls | openpyxl, pdfplumber |
| `apps/cli` | `tendersure` command: arguments in, flows out | `tendersure.flows` only |
| `apps/api` | `tendersure-api`: the local server (Flask, 127.0.0.1 only): HTTP in, flows out | `tendersure.flows` only |
| `packages/api-client` | the TypeScript client: types generated from the API's OpenAPI document | - |
| `apps/web` | the web app (React, TanStack Router, Query, Table) | `@tendersure/api-client` only |

`make test` checks those boundaries (import-linter and a web check), and that
the committed API contract matches the API. `.env` and `data/` live at the
repo root (or wherever `$TENDERSURE_HOME` points), so commands work from any folder.

## The web app

    make serve      # builds the web app; the API serves it at http://127.0.0.1:8765/
    make dev        # while working on it: the API on :8765 and Vite on http://127.0.0.1:5173/

Open the 127.0.0.1 address rather than localhost. On macOS, `localhost` tries
IPv6 first, where another program (the AirPlay Receiver on 5000, for one) may
answer instead. The server refuses to start on a port another program holds:
use `tendersure-api --port <n>`.

An exercise is one client's round, in two steps, each a conversation with the
agent (spec 22 D):

**1. Categories.**
- Read the client's draft list as written: one tab, or several read as one
  draft.
- Say what you want from it. The agent refines it from the approved lists of
  past clients first, and the web second.
- When the client agrees, **Approve this version** with its round: the list
  is written and stored in the bank as the client's approved list.

**2. Criteria** are then written for it:
- **Start from the meeting draft.** Upload the criteria the team drafted with
  the client (usually one tab per group of categories) and say what you want
  from it. The system proposes which tab each group takes and marks the ones
  to check. Version 1 is the draft as it is; the agent then works on your
  request at once. With no meeting draft, every category is copied from the
  closest past sheet in the bank instead.
- **Keep refining.** Each message is worked through with the agent's tools.
  It answers from past work in the bank first, and from the web when the bank
  has no answer, saying which source. It replies with what it changed and
  where, or asks one question.
- **Click a row** to point your next message at it.
- **Undo** steps back one reply.
- **Write the workbook** saves the current version, checked, into
  `builds/`.

The agent's instructions name no client. What a client wants comes only from
the team's messages, which are kept as comments; later jobs are offered them
and apply one only when asked. The AI needs a working model in `.env`.

An exercise also holds the client's files, reads their draft category list
exactly as written (one tab, or several tabs as one draft), and checks
uploaded workbooks: the report lands in the exercise's `checks/` folder and
the workbook is never changed. The **Bank** page shows all
past work by client, each workbook and category list with its source and each
sheet with its grade. It adds workbooks and lists, and keeps each client's
names (spec 22 A2). Everything stays on this machine, in `workspaces/`
(git-ignored).

After changing the API, regenerate its contract and the web app's types:

    make contract

## The team server on Render

One Render web service holds the team's one bank (spec 20). It's built from
the `Dockerfile` and set up by `render.yaml`. The bank, learned files,
exercises and cached model answers live on its persistent disk at
`/app/home`. The image holds code only.

1. In the Render dashboard: **New → Blueprint**, then pick this repository.
   Render reads `render.yaml` and asks for `GEMINI_API_KEY` and
   `GEMINI_PAID_TIER` (`yes`: the key's project must have billing on).
2. After the first deploy, open **Environment** and copy
   `TENDERSURE_PASSWORD`. The browser asks for the user name `team` and that
   password. Share it with the team only, never with a client.
3. Move the bank in. In **Connect → SSH**, add your SSH key, then from the
   repo root run:

       scp -s -r data workspaces .cache <service-ssh-address>:/app/home/

4. Open `https://<name>.onrender.com/`. Home should show the same workbook,
   sheet and question numbers as this machine.

Deploys are manual (**Manual Deploy**). A deploy restarts the one instance,
which cuts off any running job, so deploy when no job is running. The CLI
runs in the service's **Shell** against the same home, for example
`tendersure bank show`. Render snapshots the disk daily and keeps 7 days.

To try the image locally:

    docker build -t tendersure .
    docker run --rm -p 10000:10000 -e PORT=10000 -e TENDERSURE_PASSWORD=<16+ chars> \
      -v "$PWD/data:/app/home/data" tendersure

## Run

Client workbooks are confidential: keep them out of the repo (`sample file/`
is git-ignored) and point the commands at their folder. For years of history,
any folder works, with subfolders (e.g. one per year).

    # 1. Put the history in the bank (data/bank.sqlite), with its standing, and write the reports.
    #    Run it again whenever workbooks are added: only new or changed files are read.
    #    --standing: approved (the team's final) | generated (our output) | past (before the tool)
    tendersure ingest "sample file" --standing past --round 2026 --out reports
    #    a backup bank file brings its workbooks back:  tendersure ingest data/backup-*/bank.sqlite --standing past
    #    -> reports/validation_report.xlsx   findings by rule, by sheet
    #    -> reports/bank.xlsx                answer-type reference, bank, conflicts

    # 2. A client's criteria are drafted in the app, in a conversation (an exercise's Criteria page).
    #    What the team asked before is kept as comments; list, add or switch them here:
    tendersure comments list --client PSI           # add, import, on, off

    # 3. The category table from a client's notice
    tendersure categories "sample file/<notice>.pdf" --client ERCS --version 2026-09-ext \
        --out data/ercs_categories.csv [--diff data/ercs_categories_old.csv] [--engine layout|llm|both]
    #    layout: table geometry, no network (a bordered table, or panels side by side)
    #    llm:    a model reads the PDF; every word is checked against the PDF text
    #    both:   run both, reconcile per category, report disagreements

    # 4. Check a workbook (the platform's rules, the template, codes)
    tendersure check "out/<workbook>.xlsx" --client ERCS \
        [--categories data/ercs_categories.csv] [--against <generated workbook>]
    #    -> reports/<name>_check.xlsx   every problem by sheet and row; exit code 1 on errors.
    #    Never changes the workbook. --against lists what changed since generation.

    make test                       # synthetic data; corpus tests run if "sample file/" exists

## Model steps: privacy first, any provider

**Nothing identifying leaves the machine.** Every model request is anonymised
inside the model client (`privacy.py`), so no step can skip it:

- client names become `[CLIENT]` (the client being worked on) and
  `[CLIENT-B]`, `[CLIENT-C]`… for the others: every client code in the bank,
  and every full or other name in the clients' records (Bank page, or
  `tendersure bank client`). A client with no record is hidden by its code
  only, and the Bank page says so
- sheet codes become `[REF-n]`; emails, URLs and phone numbers are replaced
- notices: only the category table is sent, never the narrative (which
  identifies an organisation even without its name) and never the raw PDF
- extra names to hide go one per line in `data/privacy_terms.txt`
- if anything identifying survives, the request is **refused**, not sent
- the exact text sent is logged in `.cache/llm_outbox/` for audit

Anonymisation hides *who*; the question wording itself is still the clients'
work. So providers are restricted to ones that do not train on it:

| Backend | Setting | Guarantee |
|---|---|---|
| Gemini, your own key | `TENDERSURE_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_PAID_TIER=yes` | refuses to run unless you confirm a paid-tier key (unpaid: Google may use prompts and humans may read them) |
| OpenRouter | `TENDERSURE_PROVIDER=openrouter`, `OPENROUTER_API_KEY` | every request carries `data_collection: deny` and `zdr: true` |

Copy `.env.example` to `.env` and fill it in (git-ignored).

## Years of history: no QA on ingest

Past sheets are evidence, not deliverables; an error in one only matters if
it is copied. So ingest needs no human review, however much history goes in:

- **Every sheet is graded automatically** (`trust.py`): clean, fixed on reuse,
  quarantined (broken marks or identity: never copied, wording still counts),
  or superseded (an earlier copy). The validation report opens with a Health
  tab by client and year.
- **Within a client, the majority is the convention.** If 90% of a client's
  uses agree (80% over 10+ uses), a copied row that disagrees is corrected on
  reuse and the change noted. More history means more of these settle
  themselves.
- **Standing rulings** (`data/rulings.csv`) settle a client's inconsistent
  field once; how the new brain asks for them is part of spec 22 D.
- Corpus folders may have subfolders (one per year); parsed workbooks are
  cached in `.cache/` and re-read only when a file changes.

## The bank

`data/bank.sqlite` holds all past work, with sources (spec 22 A2):

- **criteria workbooks**: every sheet and question as written, and the
  workbook's bytes (for the client's styling);
- **category lists**: a client's draft as written, the team's approved
  list, with groups and QED codes;
- **client records**: each client's code, full name and other names.
  Model calls hide every one of them, and the check flags them in another
  client's workbook. No client is named in the code.

Each workbook and list has a **standing**:
- approved: the team's final;
- generated: our output, not yet approved;
- past: work from before the tool;
- draft: for a list, the client's draft.

It also has a round, a date and a note. Each sheet has its country (from
its code), its group (from the client's approved list of the same round)
and its grade. Of two near-identical sheets, the approved one is kept.

`ingest` adds workbooks. Everything else reads from the bank, never from the
original folder, so the history can be archived once it is ingested. The
bank holds client data and is git-ignored.

    tendersure bank show                                   # by client: workbooks, standings, grades, lists
    tendersure bank source <hash|file name> --standing approved --round 2026 --note "..."
    tendersure bank client ERCS --name "<full name>" --alias "<other name>" --country ET
    tendersure bank list "<list>.xlsx" --client PSI --tab "<tab>" --standing approved --round 2026
    tendersure bank reread                                 # read every stored workbook again

## Layout

    pyproject.toml   monorepo root: shared tool settings, marks where .env and data/ live
    Makefile         make install | test
    packages/core/   the tendersure package: pyproject.toml, src/tendersure/, tests/
    apps/cli/        the tendersure command (tendersure_cli): pyproject.toml, src/, tests/
    apps/api/        the local API server (tendersure_api, Flask): pyproject.toml, src/, tests/
    apps/web/        the web app (React, TanStack)
    data/            the bank and learned files (client data, git-ignored)

    packages/core/src/tendersure/flows/   the steps the apps call: ingest, bank, categories, drafts, check;
                     common.py: where the sheets come from, which model runs (Model). Never prints or exits.
    packages/core/src/tendersure/brain/   the new brain (spec 22 D): empty until built; the body never uses it

    packages/core/src/tendersure/   the body (spec 22 A)
      paths.py       where .env and data/ live ($TENDERSURE_HOME, else the repo root)
      schema.py      column map, answer-type codes, section keys, constants
      parser.py      workbook -> structured Row objects (deterministic)
      store.py       the SQLite bank: workbooks, lists, client records, sources;  bank.py  question bank and
                     conflicts;  trust.py  sheet grades, rulings
      validate.py    the platform's rules and the template rules (check + fix)
      check.py       check a workbook (read only)
      categories.py  notice PDF -> category table by layout;  category_llm.py  the same by a model, verified
      drafts.py      a client's draft list, read as written;  previous.py  their previous list (names only)
      plan.py        the sheet plan: a copy of a source sheet, marks maths, adding and dropping rows
      writer.py      plan -> Excel in the source's own styling
      reports.py     the validation report and the bank workbook
      acronyms.py    acronyms from a Short Name, by the team's letter rule
      llm.py         model access (OpenRouter or Gemini);  privacy.py  anonymisation, fails closed
      similarity.py  TF-IDF ranking;  grouping.py  rewordings of one question;  parallel.py  thread pool
      testing.py     synthetic workbooks for every party's tests (no client data)

## Rules to keep

- The model selects; the code assembles. Never let a model write Excel rows.
- No provider lock-in: model access only through `llm.py`.
- Validate on ingest. Nothing unvalidated enters the bank.
- The bank suggests, never enforces.
- Marks are a client decision. Code enforces the 100 total; a human sets
  the split.
