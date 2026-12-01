# Spec 22: The body and the brain

## Why

TenderSure has two parts:
- **The body** reads workbooks, keeps the bank, writes the upload workbook,
  checks it, and calls the AI safely. It works: PSI's 77 sheets all come out in
  the template, all total 100, with no errors.
- **The brain** decides what to build and how to apply comments. It failed:
  every client comment was turned into code or a rigid rule, and that broke on
  the next client. Examples:
  - PSI's Fayda ID (`generate.py`);
  - PSI's firms vs individuals rule (`gating.py`);
  - PSI's TL naming (`naming.py`);
  - Amref's eligibility rule (`refine.py`).

This spec splits the two, deletes the old brain and rebuilds it around the
design in "TenderSure: how to build the app" (2026-11-20). There:
- the system drafts from past work;
- the user prompts fixes, each applied in full;
- every comment is stored as content.

## Decisions (2026-11-20)

- **Split, then delete.** The old brain is moved out, the body is proven
  unchanged, then the old brain is deleted. It is not kept as a running legacy
  path.
- **The team's template rules are content, not code.** These become the team's
  stored comments, for all clients:
  - marks in two columns;
  - the Eligibility column;
  - option scores equal to marks;
  - the Yes/No answer-type rule;
  - short names and acronyms on uploads;
  - the sub-category question;
  - the gate question and Applies To.

  The code keeps their fixers as **abilities** the AI can call.
- **Same repo, new branch** (`body-and-brain`).

## A. The body

The body is what stays true for a client we have never met: the upload
platform's format, the bank, and safe AI access. It never names a client,
country, department or category.

| Part | From today's code |
|---|---|
| Reading workbooks, drafts and notices | `parser`, `schema`, `categories`, `category_llm`, `previous`, and the reading half of `refine` (`read_draft`, `visible_tabs`, `Draft`) |
| The bank and sheet grading | `store`, `bank`, `trust` |
| The sheet model and marks maths | From `generate`: `Target`, `Plan`, `PlannedRow`, `share_marks`, `spread_marks`, `rebalance_to_100`, `check_total`, `MarksError`, `insert_rows`, `drop_row`, `to_sheet` |
| Writing | `writer`; the validation and bank reports from `reports` |
| The platform's rules (on ingest and before writing) | `validate.py` lines 1–276: answer types, options, marks and sums, text, upload flags, identity; `check_corpus` |
| Checking a workbook | `check`: layout, codes, blocks, other clients' names, comparison with the generated version |
| Abilities (called, never applied on their own) | The fixers: `fix_marks_columns`, `fix_upload_flags`, `fix_stray_options`, `fix_option_scores`. Short-name drafting (`naming.acronym_for`). Setting Applies To on a row. Placing a question in a section |
| AI access and privacy | `llm`, `privacy`, `parallel` |
| Matching helpers | `similarity`, `grouping` |
| Plumbing | `paths`, `learned_store`, `testing` |

**Taken out of the body**, because they name a client or a country:
- `CLIENT_NAMES` and `CLIENT_ALIASES`, which come from the bank and data
  instead;
- `check_kenya_columns`;
- the Fayda ID wording.

**An import rule enforces the line:** the body never imports the brain.

## A2. The bank: all past work, with sources

**What the bank holds today (2026-11-20).**
- 2 workbooks:
  - ERCS's final criteria, 58 sheets;
  - PSI's run 26, 77 sheets. This is our own generated output, and it is not
    marked as generated.
- The older history is only in `data/backup-2026-10-30/bank.sqlite`: ILRI 47,
  NRC 51, SNV 6, ERCS 12, from 4 workbooks. Nothing records why the bank was
  rebuilt without it.
- Category lists are not stored at all.
- A sheet records its client, year and file; a row records nothing.

**Decided (2026-11-20): the bank holds all past work, with sources.**

1. **Restore the history.** Bring the 4 workbooks in the backup back into the
   bank. They are re-read from the BLOBs the backup stores, so the original
   files are not needed.
2. **Record a source on every sheet:**
   - client;
   - country (from the sheet code or the brief);
   - category and group;
   - the round it came from;
   - the date;
   - its standing: **approved** (the team's final, uploaded), **generated** (our
     output, not yet approved) or **past** (history from before the tool).

   A row carries its sheet's source. Our run 26 for PSI is stored as
   **generated** until the team says it is approved.
3. **Store category lists in the bank**, with the same source: a client's draft
   (as written), and the team's approved list (for example the team's own
   Amref list and PSI's list). The matcher (part D) reuses them.
4. **The bank page shows** what is in the bank by client, with each workbook's
   and list's standing and source, and the grade of each sheet.

   Correcting the bank in the app (conflicts, grades) is not in this spec.

The bank is part of the body, so this comes before part D.

## B. What is deleted

Every module that decides what to build or applies comments, and the routes,
pages and tests that use them:

- **Building decisions** (`generate`):
  - `Generator.plan`'s source choice;
  - `finalise` and its template steps;
  - `place_eligibility`, `set_organization_types`, `_national_id`.
- **Comment and answer handling:**
  - `gating`, `yesno`, `naming` (apart from `acronym_for`), `glossary`;
  - `requirements`, `client_rules`, `rule_checks`;
  - `selectors`, `reviewer`, `review` (the Decisions grammar);
  - `research`, `learned_review`, `benchmark`, `profile`, `suggest_rules`.
- **The category list:**
  - the `refine` proposal and review workbooks;
  - `catlist`;
  - `brief`, which is rebuilt as the job's brief;
  - `check_ai`, `evaluate`, and the QA report in `reports`.
- **Data:** client rules and rulings files are not deleted. They are kept as
  input for part D.

Before deleting:
- **Tag the last commit** `before-brain-rebuild`.
- **Keep the yardsticks** outside git:
  - PSI's run 26 workbook;
  - the team's Amref list.

## C. What the app can do between deleting and rebuilding

It can:
- create an exercise;
- upload files;
- add workbooks to the bank;
- read a client's draft;
- check a workbook.

It cannot:
- build criteria;
- shape a category list.

The pages for those say so.

## D. The new brain (built after A–C, each step with its own tasks)

In the order of the design draft:

1. **The job and its brief.** The system drafts the brief from the client's
   files; the user corrects it.
2. **Stored comments.** A comment is content:
   - its words;
   - who said it and when;
   - where it applies (client, country, groups, sections, or all);
   - pattern or specific;
   - on or off.

   The team's template rules (decision 2) are the first comments, for all
   clients. PSI's and Amref's past comments follow, in their own words.
3. **The matcher.** It picks the closest past list or sheets, and says why in
   one line.
4. **The draft builder.** It copies the source and applies the matching
   comments in full through the body's abilities. The checker runs after.
   Every change has a reason and a source.
5. **The prompt handler.** Many prompts are taken at once. Each is applied in
   full and reported where it landed ("58 sheets, skipped 4 Medical"), and the
   user undoes it if it is wrong. When the AI cannot settle a prompt, it asks
   one question.
6. **The review.** After every build or prompt, the system lists:
   - the few points it could not settle, each as one question;
   - the checker's findings;
   - where each comment landed.

   The user answers those points or writes prompts. This replaces the old QA
   workbook and its Decisions answer grammar (deleted in part B). There is no
   Excel round trip and no answer syntax to learn.
7. **Carrying forward.** A new job is *offered* earlier comments whose context
   matches. The team switches each on or off. Nothing carries over silently.

## Acceptance

- **The split (A).** All tests of the body pass, and the import rule holds.
  The validation report and bank report for the bank are unchanged.
- **The delete (B, C).** `make test` passes with the brain's tests removed. The
  app runs and states what it cannot do yet.
- **The rebuild (D):**
  - PSI's three rounds of comments, entered as content with no code change,
    reproduce run 26.
  - Amref's draft plus the team's comments, as content, reaches the team's
    list.
  - Adding a client needs no code change.

## As built: step A, the split (2026-11-20, branch `body-and-brain`)

**Three mixed files were cut, and the body's last link to the client rules was
removed.** Every cut is a move: the code is unchanged.

| Was in | Moved to | What moved |
|---|---|---|
| `generate.py` | **`plan.py`** (body, 391 lines) | The sheet plan (`Target`, `Plan`, `PlannedRow`, `Suggestion`), the marks maths (`share_marks`, `spread_marks`, `rebalance_to_100`, `check_total`, …), and adding and dropping rows. `generate` imports them back for the brain modules that still use them |
| `refine.py` | **`drafts.py`** (body, 290 lines) | The draft reader (`read_draft`, `visible_tabs`, `tab_group`, `Draft`, …) |
| `refine.py` | **`previous.py`** | `Previous`, the previous-list holder |
| `reports.py` | **`qa_report.py`** (brain) | The QA report of a generated workbook |

`check.check_workbook` no longer imports the client-rule checks. The flow
passes them in as `extra`.

**Sizes.** The body is 22 modules, 4,777 lines. The brain is 22 modules, 7,080
lines.

**A new import-linter contract, "The body never uses the brain"**, lists both
sets. All 5 contracts are kept.

**Checked:**
- 368 Python tests;
- the import contracts;
- the web import check;
- the API contract check: unchanged;
- the typecheck and 17 web tests.

All pass, as before the split. `make` itself cannot run on this machine until
the Xcode licence is accepted, so its steps were run one by one.

**Not done in A, moved to A2 (done there, see below).** The body still holds client data in code:
- `schema.CLIENT_TOKENS` and `CLIENT_NAMES`;
- `privacy.CLIENT_ALIASES`;
- `check.check_kenya_columns`.

Client names and full names belong in each client's record in the bank. That
also hides a new client's full name better: today "Amref Health Africa" is
sent as "[CLIENT] Health Africa". The Kenya columns become team content in
part D. Comments that cite a client as the reason for a rule stay: they are
history, not behaviour.

## As built: steps B and C, the delete (2026-11-20)

**Kept outside git first.** Commit `7fbae11` is tagged `before-brain-rebuild`
(the old brain, working). These yardsticks are in `samples/yardsticks/`
(git-ignored), with a README there:
- PSI's run 26: the workbook, its QA file, its settings, its categories table,
  and PSI's client rules and rulings;
- the team's Amref list, with Amref's draft;
- the team's Amref comment logs.

**Deleted:**
- **Core brain modules (22):**
  - building: `generate`, `requirements`, `gating`, `yesno`;
  - names: `naming`, `glossary`;
  - client rules: `client_rules`, `rule_checks`, `profile`, `suggest_rules`;
  - AI and review: `selectors`, `reviewer`, `review`, `qa_report`, `check_ai`, `evaluate`;
  - research and learning: `research`, `learned_review`;
  - the category list: `refine`, `catlist`, `brief`, `benchmark`.
- **Flows:** `benchmark`, `catlist`, `evaluate`, `generate`, `learn`,
  `refine`, `research` and `rules`. `common` lost its learned-file and
  research helpers. `categories` lost the table checks and the client-list
  import. `check` lost the Yes/No book, the client rules, the AI read and the
  rule suggestions.
- **CLI subcommands:** `refine`, `refine-evaluate`, `research`, `learn`,
  `glossary`, `generate`, `privacy-check`, `evaluate-model`, `evaluate`.
  `ingest`, `categories` and `check` stay.
- **API routes:**
  - the list and its comments;
  - the categories table;
  - generate (runs, answers, apply, final, bank, preview);
  - benchmark, client rules and profile.

  The API contract dropped from 38 paths to 15.
- **Web:**
  - the categories and generate pages;
  - the Decisions, finish, benchmark, profile, client-rules and preview cards;
  - the comment-list components;
  - the review helpers (answers, triage, items) and their tests;
  - `DataTable`, which nothing used.

**Kept as abilities (body):**
- `acronyms.acronym_for`, moved out of `naming`. It gives the same acronyms.
- New: `plan.from_sheet`. It copies a source sheet into a plan unchanged, the
  generic part of the old generator's start: rows, sections, totals, marks.
- `tendersure/brain/`: an empty package for the new brain. The import rule
  now forbids the body from using `tendersure.brain` and `tendersure.flows`.

**C: what the app does in between:**
- Exercises, uploads, and the bank (unchanged).
- **The client's draft**, read as written, with the rows shown. Reading the
  same file again keeps the tabs read last time, and the confirmation names
  the change (the 11 Nov loss of a tab, issue 1a). The brief box is kept for
  part D.
- **Checks:** a Check button on each uploaded `.xlsx`, run as a job (new route
  `POST /api/exercises/<id>/check`). The report goes to `checks/`.
- A notice on every exercise says that building and shaping are being rebuilt.

**Tests:**
- **The classifier.** Tests were sorted by what they use: a test that touched a
  deleted module or flow went; the rest stayed. That was 55 of 180 in
  `test_pipeline`, 7 of 17 in `test_draft_tabs_previous`, and none of
  `test_flows` or `test_catlist`.
- **New tests:**
  - `test_body.py`: the copy, the marks maths, adding and dropping rows, the
    writer and the check on a written workbook. Every old test of these went
    through the deleted generator.
  - `test_check.py` for the new route.
  - New CLI tests.
- **Totals:** 167 Python tests. The 5 import contracts are kept. The web
  typechecks and builds; it has no unit tests left (`passWithNoTests`).
- **Checked by hand:** the real server, Amref's draft, and a check job on PSI's
  criteria draft (842 errors in 4 s, report written to
  `workspaces/psi/checks/`).

**Not done yet:**
- The client names still in the body's code move to the bank in A2.
- The 22 `EGM.md` contracts describe the code before B. They are not
  committed and need a fresh bootstrap.

## As built: step A2, the bank (2026-11-25)

**What the bank holds now** (`tendersure bank show`; a copy of the bank from before this step is in
`data/backup-2026-11-25/`):

| Client | Workbooks | Category lists |
|---|---|---|
| ERCS | final criteria, 58 sheets (approved, 2026-2029); the older 12 sheets (past, superseded by the final) | the invitation's list, 58 (approved) |
| PSI | run 26, 77 sheets (generated); the team's final, 77 sheets (approved) | the team's final list with QED codes, 77 (approved) |
| AMREF | none yet | the published advert's list, 58 (approved, 2027-2028); Amref's draft as sent, both tabs, 94 (draft); the team's proposal, 62 (past: Amref published a different list) |
| ILRI, NRC, SNV | 47, 51 and 6 sheets, restored from the 2026-10-30 backup (past) | none |

In all: 7 workbooks, 328 sheets, 28,567 questions, 5 lists.

**Built.**
- **A source on every workbook and list:**
  - its standing: approved, generated, past, or draft for a list;
  - its round, its date and a note.

  Every sheet records:
  - its country, from its code;
  - its group, from the client's list of the same round. Category numbers
    change between rounds, so a list of another round gives no group;
  - its grade, kept in the bank.

  Workbooks are added with a standing (required). A workbook's or list's
  source can be corrected. A new standing grades every sheet again: of two
  near-identical sheets, approved is kept over past, and past over
  generated.
- **History restored.** `ingest` takes another bank file, such as a backup,
  and brings its workbooks back from the bytes it stored.
- **Category lists stored as written**, from one tab or several read as one.
  Groups, sub-categories and a codes column (QED) are kept. A previous list's
  supplier tabs are never read.
- **Client records** hold each client's code, full name, other names and
  country. `schema.CLIENT_TOKENS`, `CLIENT_NAMES` and
  `privacy.CLIENT_ALIASES` are gone. Privacy, the check's "another client's
  name" rule and the question keys all read the records and every client
  code in the bank. "Amref Health Africa" is now sent as `[CLIENT]`.
- **The four Kenya-template columns are read and written as the team fills
  them.** These are Evaluation, Eval Options, Eval Options Scores and Verify
  Against. PSI's team checks "Years in business" against the Trade Licence
  (Verify Against = TL). The check's Kenya-column rule is deleted: a client
  rule in the body, which the team's own work contradicted. `bank reread`
  read every stored workbook again to pick the columns up.
- **Where it is used:**
  - **The Bank page:** add workbooks with their source, add a list (pick its
    tabs), and by client: the record (names), each workbook (source, grades,
    sheets with group and grade), and each list (source, categories).
  - **The CLI:** `ingest --standing …`, and `bank show | source | client |
    list | reread`.
  - **The API:** `/api/bank/contents`, `/api/bank/workbooks/<hash>`,
    `/api/bank/clients/<code>` and `/api/bank/lists[...]`.
- **Notices printed as panels side by side** (Amref's 2027-2028 advert: "# CATEGORY TITLE" twice in
  the header, no row borders, sub-categories as "-" lines) are read by the layout engine too: 58 of 58
  categories, groups and sub-categories. The footnote under the table ends it. The bordered table (ERCS)
  reads exactly as before.
- **Fixed on the way:**
  - a request that did not match its schema answered 500 when it carried a
    file (the error tried to echo the file back);
  - the README still named the deleted `privacy-check` command.

**Tests.** 178 Python tests pass (11 new) and the 5 import contracts are
kept. The contract is up to date (21 paths), and the web typecheck and build
pass. The page was not opened in a browser: the browser tool was not
connected.

**Open, for the team:**
- PSI has no full name in its record: none of its files names it. Add it on
  the Bank page.
- TASL and SCHINDLER were in the old code's list. They have records with no
  sheets, so they stay hidden.
- Do we have PSI's draft list as PSI sent it? `PSI Categories Draft.xlsx`
  carries the tab "Change after proposition" and differs from the final list
  in 47 rows, so it was not stored as PSI's draft.
- **The team's final, PSI-ET-2026-033:** rows 1 and 2 are empty. The sheet
  has no code, shows under "no client" and is quarantined.
- **The team's final, 30 sheets:** "declared in default" is worth 3 marks
  but its best option scores 2.
- Run 26 and the team's final are not near-identical, so both are graded
  clean. The matcher (part D) prefers approved by standing.

## Decided for D (2026-11-25)

**Amref replayed on paper** (build-order step 1; the details, with client wording, are in
`reports/TenderSure - Amref replayed on paper.md`, git-ignored):
- **The team reuses row by row; it never copied one whole list.** Its 62-row
  Amref proposal took:
  - 24 rows from PSI's approved wording;
  - 36 from Amref's own draft;
  - 2 from elsewhere.

  Amref then rewrote 13 rows before publishing 58.
- **The team's 16 comments ask for a handful of moves:**
  - reuse another list's wording;
  - reuse its groups;
  - drop by source;
  - split, merge, rename, remove words;
  - move to a group.

  The comment loop never reached the list; the team pasted it in.
- **So the matcher works per category, and every row keeps its source.**

**Answers to the open questions:**
1. **The first target is the criteria workbook**, where the team spent the
   most hand work. The yardstick is PSI's three rounds of comments, stored as
   content, taking the drafted workbook to the team's final (approved) PSI
   workbook, not to run 26. The category list follows on the same comment
   store and prompt handler.
2. **Only the team writes comments.** Each comment names who said it (the
   client, or a team member). The client never logs in.
3. **Pointing at a place: click, then write.** The team clicks the sheet or
   row, and the comment is pinned to it by the sheet's code and the question's
   wording, never by a row number. Words alone still work: the system shows
   what it matched.
4. **The UI is redesigned around the job loop.** The brain's core and its API
   come first, with no new pages. Then the job page is prototyped in variants
   to choose from before it is built.

## As built: step D, so far (2026-11-25)

**D2, comments stored as content** (`tendersure.brain.comments`, in the bank's `comments` table).
- **Each comment keeps:**
  - its words, as said;
  - who said it, who typed it, and when;
  - its client (none: every client);
  - its job, for a specific comment;
  - a pin: the sheet's code and the question's wording, never a row number;
  - pattern or specific;
  - on or off;
  - its round, and a note.
- **A build takes:** the comments that are on, for every client and for its
  client, plus the specific ones of its own job.
- **Where they are used:**
  - flows: `add_comment`, `list_comments`, `comments_for_job`,
    `change_comment`, `remove_comment`, `import_comments` (one JSON object
    per line);
  - the API: `/api/comments` (GET, POST) and `/api/comments/<id>` (PATCH,
    DELETE);
  - the CLI: `tendersure comments list | add | import | on | off`.
- **Typed into the real bank once, word for word** (from a git-ignored file),
  50 comments:
  - the team's 10 template rules, for every client;
  - PSI's three rounds, 30 comments. Three are off: they pointed at
    screenshots that are not in the text;
  - the team's 10 Amref list comments.

**D3, the matcher** (`tendersure.brain.matcher`).
- **It ranks with the body's retriever** (wording, group, goods or service)
  and adds the bank's facts:
  - only sheets graded clean or correctable;
  - approved before past, and past before generated;
  - a (client, round) can be left out, for a replay.
- **Each candidate comes with one line on why.** For example:
  "ERCS-ET-2026-005 (ERCS, approved, round 2026-2029, ET): wording 100% alike;
  same group (GENERAL); same kind (service)".
- **It holds no preference of its own.** "Take the questions from the
  Ethiopian jobs" is a comment, for the draft builder to apply.

**PSI replayed through the matcher** (PSI's own sheets left out; the details
are in `reports/`):
- For the 77 categories of the team's final, the matcher picks ERCS's
  approved sheets 70 times, ILRI 4 and NRC 2.
- **The source already holds 87% of the team's final questions**, word for
  word. The team kept 87% of the source's questions.
- **What separates the copy from the team's final** is about 726 rows to add
  and 723 to drop, most of them the same few changes across many sheets:
  - added: the VAT certificate (Version 3), the 30-day credit question,
    the reworded office evidence and trade references, audited accounts
    (Engineering);
  - dropped: the conflict-of-interest question (round 1), the government
    supplier registration, IBAN (round 1).
- **Most of these are PSI comments already in the bank.** The rest are the
  team's own edits, which no comment states: run 26 → team final records them.
- **A comment that was off for a missing screenshot can be completed.**
  Version 3's "Add this question to all the categories in the financial
  performance section" is the 30-day credit question in the team's final.

190 tests pass (9 new), the 5 import contracts are kept, and the contract is
up to date.

**D4, the draft builder** (`tendersure.brain.build`, 2026-12-01).
- **A build is a pure function** of the bank, the job's category list (the
  client's approved list for the round) and the comments that are on.
  Undoing a comment means switching it off and building again.
- **Steps:**
  1. copy the matcher's best sheet for every category;
  2. another client's name in a copied question becomes this client's;
  3. the model reads each comment beside the job's categories (with the
     sheet each was copied from) and the draft's distinct questions (Q1, Q2…);
  4. it answers with operations from a fixed list, and the code applies them
     across the job;
  5. the fixers run;
  6. a sheet off 100 is rebalanced over the sections no comment set;
  7. the checker runs on the written workbook.
- **The abilities, none naming a client:**
  - remove, reword, add, set (marks, answer type, options, flags, short
    names, Gate Question, Applies To, Verify Against), move;
  - fix: marks columns, upload flags, option scores, Eligibility flag,
    acronyms, and short names taken from the same question in past work;
    repeated acronyms in a sheet are numbered;
  - source: copy some categories from another past sheet, chosen by country
    or client;
  - write: subtotals as sum formulas;
  - done: nothing to change, because the build or the writer already does
    it.
- **When a comment can't be settled** (it is unclear, points at something
  not in the text, or needs an ability that doesn't exist), the model returns
  no operations and one question for the team. The comment is left out of the
  build. Nothing is guessed.
- **Every change records its comment** (or "body"). Where a comment landed is
  counted from its changes. The record is written beside the workbook
  (`<name>_build.json`): each sheet's source and its reason, each comment's
  reading, landing and question, and every change.
- **Each comment's reading is cached** per comment, draft and model, so
  building again makes no model call.
- **Where it is used:**
  - the flow: `flows.build_draft`;
  - the API: `POST /api/exercises/<id>/build`, a job whose workbook and
    record land in `builds/`;
  - the CLI: `tendersure build <client> --out … [--round] [--replay]`.
- **A sheet whose code names no country** takes the country from its
  client's record (NRC is recorded as KE).

**PSI replayed through the whole loop** (`--replay`: PSI's own sheets never
copied; 37 comments on; measured against the team's final with
`samples/yardsticks/measure.py`):

| | Team's questions present | Built questions kept | Same marks | Check errors |
|---|---|---|---|---|
| Copy only, no comments read | 87.0% | 87.2% | 93.2% | 4,976 |
| With the 37 comments | 90.7% | 89.6% | 89.6% | 95 |
| Run 26 (the old brain, these comments in code) | 94.6% | 94.0% | 87.8% | 0 |

**What the comments did:**
- 24 comments changed the draft;
- 6 were already done by the build or the writer (merged blocks, wrap
  text, the category list);
- 7 came back as questions for the team, each fair: the cut-off Applies To
  rule, the firms and individuals split, the equipment for category 73,
  "not more than three" specs and "this", PSI's added Engineering
  requirements, and the cut-off Agriculture text.

The Kenyan sources of categories 010 and 054 were replaced by ERCS's
sheets, and the conflict-of-interest question was removed from all 77.

**What still separates the build from the team's final:**
- **Mostly the team's own edits, which no comment states:**
  - the trade-reference wording;
  - "rent agreement *or* utility bill", where PSI said "and";
  - completion letters split by kind of client;
  - dropping the government supplier registration.

  In the loop these are the team's prompts at review (D5).
- **The 30-day credit question** is the content of Version 3's switched-off
  "add this question" comment.
- **Two comments touched the VAT question independently**, so some sheets
  ask for VAT twice: comments are read against the copied draft, not one
  after another.

**Next:**
- **D5, the prompt handler.** Prompts written at review are applied the same
  way as comments, many at once, and reported where they landed.
- **D6, the review.** The questions, the check's findings, and where each
  comment landed.
- **Then the job page**, prototyped in variants before it is built.

**D4, checked against what the team actually typed** (2026-12-01).
- **What the team typed.** 14 prompts were pulled from the live site
  (6 briefs and 8 list comments, all signed `team` since the site has one
  login), plus the rules typed there. The details are in
  `samples/yardsticks/live/` (git-ignored). The requests fall into five
  kinds:
  - **Use a source:** "use the PSI criteria as the main way… the mark
    should be the same as PSI", and "take Litigation and Sustainable
    Procurement, questions and marks, from PSI".
  - **A concrete edit:** "add the credit period for 30 days question with
    2 marks", and "office evidence: 5 marks".
  - **A limit:** "at most three technical questions per category unless it
    lists its own".
  - **The team's template, explained:** Kal's brief says the gate question
    is set only on the organization type, and Applies To separates ID
    (individuals) from Trade License (firms). It is the full text of the
    template rule that was cut off.
  - **Broad review or advice:** "check all categories for repetition,
    mistakes and bias", "how would you better define category 31", "advise
    which category these items belong to". The old system answered "unclear"
    four times and the team kept rewording.
- **What changed so the brain resolves these kinds:**
  - **A broad request is decided, not bounced.** The model chooses the
    edits as a procurement officer would, gives each a reason (`why`, shown
    with every change), and the team undoes what it does not want. It asks
    only when content is missing: a screenshot, an attachment, "this" with
    nothing named, or cut-off text.
  - **New abilities:**
    - `limit` keeps at most n questions in a section, those named first;
    - `source` with a section copies one section, its questions and marks,
      from the closest fitting sheet, and no rebalance moves that section.
  - **The model sees which categories accept individual consultants**,
    from the list.
  - **A comment says what it is about**: the criteria, the list, or both. A
    criteria build never applies a list comment.
  - **Fixed:** a bank sheet renamed to keep two workbooks' same-named tabs
    apart is still written from its own tab.
- **Stored as comments, word for word** (20; 16 on):
  - Kal's brief, for every client;
  - PSI's brief;
  - the content PSI's Version 3 left out (the 30-day credit question, the
    Agriculture text), as the team typed it in its rules;
  - Amref's briefs and the four rules the team typed (the old brain's
    "profile" suggestions were left out: step D7 offers PSI's comments
    openly instead);
  - the Amref and Kal list comments, about the list.

  Repeated rewordings of the same request are kept, but off.
- **Not yet run with the model.** The Gemini account's prepaid credit ran
  out (HTTP 402); the build reported all 17 comments as not read, as it
  should. Without them, Amref's 58 sheets are copied from ERCS (43) and PSI
  (15). The team's brief is what should move them to PSI.

## As built: the agent replaces the batch builder (2026-12-01)

**Why.** The team asks the system the way it talks to a colleague, in turns.
Some requests are broad ("check everything for repetition"), some follow on
("no, keep 31 as it was"), and some point at a row. The batch builder read
every stored comment once, into a fixed list of edits, without seeing the
result, and nobody could follow up. The user also ruled that nothing may be
hard-coded:
- a brief typed for one job (Kal's) applies to that job only;
- the AI's instructions may not quote any client's words.

**Built:**
- **`tendersure.brain.agent`: a conversation per job.**
  - The draft starts as a copy, as before.
  - Each team message is worked through step by step: the model answers
    one step at a time with a tool and its arguments, sees the result, and
    replies when done.
  - **The tools** (all general):
    - looking: `overview`, `find`, `read`, `past` (how past work asked it),
      `sources` (the closest past sheets, with why), `remembered` (what was
      kept before);
    - changing: `edit` (remove, reword, add, set, move, limit, fix) and
      `copy` (a sheet, or one section and its marks, from another source);
    - `check`.
  - **The instructions describe only** the platform's template, how to
    work, and the tools:
    - do the request in full, everywhere it reaches;
    - decide broad requests and give reasons;
    - ask one question only when content is missing;
    - keep marks at 100.
  - A message that changes the draft makes a new version; undo steps back
    one, and starting again adds a version.
  - Every change records the message it answers and the model's reason.
  - If the model fails, nothing is saved and the conversation says why.
- **What was kept before is offered, never applied.**
  - The start note counts what is kept: for every client, and for this
    client.
  - `remembered` lists it, each item with where it came from.
  - The agent applies one only when the team asks.
  - Every team message is stored as a comment of its job.
- **Saving the draft:** a plan is saved and loaded exactly
  (`plan_to_dict`, `plan_from_dict`); the writer finds a source sheet by its
  own tab name.
- **Where it is used:**
  - the flows: `agent_state`, `agent_start`, `agent_message`, `agent_undo`,
    `agent_sheet`, `agent_export`;
  - the API: `/api/exercises/<id>/agent` (state), `/start`, `/message` and
    `/export` (jobs), `/undo`, `/sheets/<code>`;
  - the web: the exercise's new first tab, **Criteria**. The conversation
    (with the agent's live steps, the changes per sheet and their reasons,
    undo, writing the workbook) sits beside the workbook (the sheet list
    with totals and findings, the sheet's rows with the last reply's changes
    marked; click a row or a sheet title to point the next message at it).
- **Removed:** the batch path (`flows.build_draft`, the build API job,
  `tendersure build`, the batch translator). `brain/build.py` keeps the copy
  and the edits, which are now the agent's tools.

**Checked:**
- 209 tests pass with a scripted model (no network);
- the 5 import contracts are kept; the contract, typecheck and build pass;
- on the real bank, Amref's draft started in 1.4 s (58 sheets: ERCS 43,
  PSI 15) and its workbook was written and checked in 30 s;
- **not run with the real model:** the Gemini credit is used up. A message
  then fails, the conversation says why, and the draft is unchanged.

## As built: the team's way in, the meeting draft and its prompt (2026-12-01)

**How the team works** (the user, 2026-12-01):
1. The team sits with the client and drafts the first version of the
   criteria in the meeting.
2. They upload that draft together with a prompt saying what they want.
3. The system takes the draft and the note, looks at the bank, and answers.
4. The client and team keep refining. The system keeps reading the messages
   and the bank, and searches the internet when the bank has no answer.

**What a meeting draft looks like.** PSI's (`PSI Criteria Draft.xlsx`) has
12 tabs, one per group or kind of category ("PSI General", "PSI ICT", "PSI
Hotel", "PSI Eng con", …), in the template, with no sheet codes. The tabs
share most questions; their names and technical sections differ.

**Built:**
- **The first version is the meeting draft as it is.**
  - Each group of the category list takes one tab. The system proposes it:
    the words of the tab's name (an abbreviation counts: "Eng" for
    "Engineering"), then the questions only that tab asks. The proposal is
    *sure* only when no other tab comes close.
  - The team confirms or changes each group's tab before starting.
  - Each draft tab is kept under the name "draft: <tab>", so it never
    collides with the bank's sheets, and the workbook is written with the
    draft's own styling.
- **The start takes the team's prompt.** The agent works on it right after
  the draft is in. If the AI is unavailable, the draft still starts and the
  conversation keeps the prompt and the reason.
- **The agent can copy a category, or one section of it, from another tab**
  of the meeting draft: `copy` with `draft_tab`. Its overview lists the
  draft's tabs.
- **The web, when the bank has no answer.** The agent answers from past work
  first. Only then does `web` search the internet, through the model
  (Gemini's Google Search grounding; every request anonymised first), and
  return an answer with its sources. The page shows each web answer and its
  sources under the reply.
- **Where it is used:**
  - the flows: `agent_draft_tabs`, and `agent_start(draft=, tabs=,
    message=)`;
  - the API: `POST …/agent/draft-tabs`, and `…/agent/start` with draft,
    tabs, message and author;
  - the page: the start form takes the category list, the meeting draft
    (choose or upload it), each group's tab (the ones to check marked) and
    "What do you want from this draft?".

**Checked:**
- 213 tests pass; the contract, typecheck and build pass.
- On PSI's real draft and list (77 categories), the proposal took 1 s:
  - 4 groups sure: ICT, Medical, Agriculture, Transportation;
  - 7 marked to check, each with its reason. For example, Communication and
    Printing has no tab whose name or questions match; Consultancy matches
    both "PSI Consultancy" and "PSI Eng con".
- The draft started, and its 17 Engineering sheets total 110, as in the
  draft. The prompt was kept with the "out of credit" note, and the
  workbook was written in 37 s.

## As built: step 1, the category list, as a conversation (2026-12-01)

**Why:**
- Categories come first: one criteria sheet is written per approved
  category. The exercise's tabs are now **1. Categories**, **2. Criteria**,
  then Files and checks.
- The user asked for the categories step to be a conversation too.

**Built:**
- **`tendersure.brain.list_agent`: the same loop as the criteria** (the step
  loop, the session and versions, undo, every change with its message and
  reason), kept in `<exercise>/list-agent/`.
  - **Version 1 is the client's draft as read in step 1, as written:** its
    numbers, groups and sub-categories.
  - **The tools** (none naming a client):
    - looking: `overview`, `find`, `lists` (the bank's lists), `past` (how
      past lists worded a category), `check` (repetition, near-duplicates,
      a number or bullet at the start, unbalanced brackets, repeated
      sub-categories, categories without a group), `remembered`, `web`;
    - changing: `edit` (reword, remove, add, merge, split, move,
      rename_group, order_groups, sub_categories, title_case, individual);
    - from another list: `take_wording` (the closest category's wording,
      when alike enough; optionally its group and sub-categories) and
      `take_groups` (its group headings and their order).
  - **After each reply** the categories are numbered again in order, groups
    kept together. Every change is given the number the team will see, or
    "was N" for a category that went.
  - **Approving** writes the list in the client's layout (`drafts.write_list`)
    and stores it in the bank as the client's approved list for the round
    named. The criteria step starts from it.
- **The client's brief goes to the AI first** in both conversations.
- **The team's rule on how many categories** (its feedback item 9) is a
  comment for every client, about lists.
- **The bank is created when it is missing,** so a first client's list works.
- **The page:**
  - read the client's draft, then "Work on the list with the agent" with
    the prompt;
  - once started: the chat (shared with the Criteria page:
    `components/Chat.tsx`) and the list under its group headings, the last
    reply's changes marked; click a category to point the next message at
    it;
  - the brief, folded;
  - "Approve this version" with its round, then a link to step 2;
  - the client's draft can be read again, which starts a new version.
- **The API:** `/api/exercises/<id>/list` (state); `/start` and `/message`
  (jobs); `/undo`; `/approve`.

**Checked:** 221 tests pass (a scripted model; the list flows, the API, and
an approved list that step 2 then drafts for). The import contracts,
contract, typecheck and build pass. The real model has not run yet: the
Gemini credit is used up.

**Step 1's page, reviewed by version** (2026-12-01).
- **Why.** The two-column page (chat, list table, two toolbars) was "very
  crowded and almost unusable". Three layouts were prototyped on the real
  page with PSI's list; the user chose **C, review by version**. The
  prototype is kept, with its screenshots and the verdict, in
  `samples/yardsticks/prototypes/categories-layouts/` (git-ignored).
- **The layout:**
  - **Left, a timeline of versions:** the client's draft; each reply with
    its request, author and time; requests the AI could not answer (with
    "Send again"); undo and approval notes. Then Undo, Approve (the round in
    a small pop-up), the approved list and the link to step 2, and "Start
    again from the client's draft".
  - **Middle, the selected version:** the reply (its web sources, the
    steps it took) and what it changed (old → new, with the reason), or the
    whole list as that version stood (`GET …/list/versions/<n>`). While the
    agent works, its steps show here live.
  - **Right:** the brief, folded, and the next request (click categories
    of the current version to point at them).
- **Found while checking it with PSI's real reply:**
  - PSI's approved list had been read from the workbook's "Categories
    _Codes" tab, which keeps only the first sub-category of each category.
    It now takes the full sub-categories from the "Categories" tab and the
    codes from "_Codes" (bank list 6, replacing list 1).
  - `take_wording` with sub-categories never shortens a category's
    sub-categories any more: it keeps ours and reports it.
- **Found with the team's fifth request** ("keep each title up to the word
  … and make the listed items its sub-categories", for eleven categories):
  both replies ran out of their 16 steps. The agent did one category per
  pair of edits and spent most steps on `past` lookups, which do not help
  with a change of form. Now:
  - `edit` has an `itemize` action. For each named category, it moves the
    items the title lists (in its brackets, or after "e.g.", "i.e.",
    "including"...) into its sub-categories and shortens the title. With
    `up_to`, the title is kept up to and including that word. "etc." is
    left out, and any sub-categories the category already has are kept.
    Its result shows each new title with its items, so the agent can fix
    an item.
  - `past` ranks a past category by how many of the searched words it
    holds, so a few words still find a long wording.
  - The instructions say that `past` is for wording and grouping, not for
    changes of form, and that one edit can change many categories.
  - The step limit is now 24. When a message runs out of steps, the agent
    gets one more call to reply with what it did and what it did not get
    to, followed by a note that it stopped at the limit.
- **Found with the seventh request** ("check all categories for
  redundancy, repetition and mistakes, and fix them"): all 16 changes were
  faithful, and nothing was lost. But the reply quoted "old" wordings for
  four categories that were in no version, past list or brief (the model
  wrote them from memory). It also stopped after 18 steps and offered to
  tidy nine more categories instead of fixing them. Now:
  - The instructions say not to quote old wordings, because the team sees
    each change with its true old and new wording. They also say to finish
    what was asked rather than offer the rest.
  - `reword` takes `texts` ({number: its wording}) to reword many
    categories in one step.
  - `check` names spacing and punctuation slips, each with the categories
    that have them: no space before a bracket, a space inside one, "etc"
    without its full stop, no space after a comma, a double space, and a
    wording that ends with a full stop.
- **Found with the eighth request** ("fix the spacing and punctuation
  slips in every category"): it took 4 steps, rewording 12 categories in
  one edit, and `check` came back clean afterwards. Nothing was lost. But it
  also changed words: "&" to "and", hyphens, "Finance" to "Financial",
  plurals, and lists put in brackets. Its reply described changes that were
  not made and left out ones that were. The edit's result had said only
  "12 changes to categories …", so the reply described what the agent meant
  to do. Now:
  - Each edit's result lists the changed words of each category (up to
    30): `"Pump, Spring" -> "Pumps, Springs"`, `removed "…"`,
    `sub-categories: added '…'`.
  - The instructions say to describe only what those results show, and that
    a request about spacing or punctuation changes no words.
