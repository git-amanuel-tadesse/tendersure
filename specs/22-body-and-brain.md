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

**Next, D4, the draft builder:**
- copy the matched source (`plan.from_sheet`);
- apply the job's comments in full, through abilities that name no client
  (add, remove or reword a question, set marks, set a field, limit Applies
  To). The model reads each comment, anonymised, and returns which
  abilities to use and where;
- run the checker;
- every change gets a reason (the comment) and a source.

The yardstick: PSI's draft, built this way with the 50 comments, measured
against the team's final.
