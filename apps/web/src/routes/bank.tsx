/** The bank: all past work, with sources (spec 22 A2). Workbooks and category lists are added with their
 * standing; each client's record holds the names privacy hides; each sheet shows its grade. */
import { links, type Schemas } from "@tendersure/api-client";
import { createFileRoute } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";
import { JobPanel } from "../components/JobPanel";
import {
  Badge, Button, Card, Check, cx, Empty, ErrorNotice, Field, Input, linkButton, Notice, PageTitle, Select, Stat,
} from "../components/ui";
import {
  keys, type ListStanding, type SourceFields, type Standing, useBank, useBankActions, useBankContents, useIngest, useJob,
  useLatestJob, useListItems,
} from "../lib/api";

export const Route = createFileRoute("/bank")({ component: BankPage });

type Client = Schemas["BankClient"];
type Workbook = Schemas["BankWorkbook"];
type List = Schemas["BankList"];

const STANDINGS: { value: Standing; label: string }[] = [
  { value: "approved", label: "Approved: the team's final" },
  { value: "generated", label: "Generated: our output, not yet approved" },
  { value: "past", label: "Past: work from before the tool" },
];
const LIST_STANDINGS: { value: ListStanding; label: string }[] = [
  { value: "draft", label: "Draft: the client's draft, as written" }, ...STANDINGS,
];
const STANDING_TONE = { approved: "good", generated: "warn", past: "neutral", draft: "info" } as const;
const GRADE_TONE = { clean: "good", correctable: "info", quarantined: "bad", superseded: "neutral" } as const;
const GRADE_HINT: Record<string, string> = {
  clean: "reused as it is", correctable: "reused, with its known slips fixed",
  quarantined: "never copied: it breaks a platform rule", superseded: "an earlier copy of another sheet",
};

function StandingBadge({ standing }: { standing?: string | null }) {
  if (!standing) return <Badge tone="bad" title="added before sources were kept: set it">no standing</Badge>;
  return <Badge tone={STANDING_TONE[standing as keyof typeof STANDING_TONE] ?? "neutral"}>{standing}</Badge>;
}

const pick = (list: FileList | null) => [...(list ?? [])].filter((f) => f.name.toLowerCase().endsWith(".xlsx") && !f.name.startsWith("~$"));
const blank: SourceFields = { standing: "" as Standing, round: "", date: "", note: "" };

function BankPage() {
  const bank = useBank();
  const contents = useBankContents();
  const latest = useLatestJob(undefined, "ingest");
  const ingest = useIngest();
  const jobId = ingest.data?.id ?? latest.data?.id;
  const job = useJob(jobId, [keys.bank]).data;
  const result = job?.status === "done" ? (job.result as Record<string, number> | null) : null;
  const clients = contents.data?.clients ?? [];
  return (
    <>
      <PageTitle title="Bank" subtitle="All past work, with its source: each client's criteria workbooks and category lists. Every build starts from here." />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="space-y-6">
          <AddWorkbooks ingest={ingest} />
          <AddList clients={clients.map((c) => c.code).filter(Boolean)} />
          {jobId && (
            <Card title="Last workbooks added">
              <JobPanel jobId={jobId} refresh={[keys.bank]} />
              {result && (
                <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <Stat label="Added" value={result.added} />
                  <Stat label="Unchanged" value={result.unchanged} />
                  <Stat label="Replaced" value={result.replaced} />
                  <Stat label="Conflicts" value={result.conflicts} />
                </div>
              )}
            </Card>
          )}
        </div>
        <div className="space-y-6">
          <Card title="In the bank">
            {bank.data?.exists ? (
              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-3">
                  <Stat label="Workbooks" value={bank.data.workbooks} />
                  <Stat label="Sheets" value={bank.data.sheets} />
                  <Stat label="Questions" value={bank.data.questions.toLocaleString()} />
                  <Stat label="Category lists" value={bank.data.lists} />
                </div>
                <div className="text-xs text-zinc-500">Last workbook added {bank.data.last_ingest ?? "–"}</div>
              </div>
            ) : (
              <Notice tone="warn">Empty: add workbooks to start.</Notice>
            )}
          </Card>
          <Card title="Reports">
            <div className="flex flex-col gap-2 text-sm">
              <a className="text-accent-700 hover:underline" href={links.bankReport("validation_report.xlsx")}>validation_report.xlsx</a>
              <a className="text-accent-700 hover:underline" href={links.bankReport("bank.xlsx")}>bank.xlsx</a>
              <span className="text-xs text-zinc-500">Written each time workbooks are added.</span>
            </div>
          </Card>
          <Card title="Grades">
            <ul className="space-y-1 text-sm">
              {Object.entries(GRADE_HINT).map(([g, hint]) => (
                <li key={g}><Badge tone={GRADE_TONE[g as keyof typeof GRADE_TONE]}>{g}</Badge> <span className="text-zinc-600 dark:text-zinc-400">{hint}</span></li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-zinc-500">Of two near-identical sheets, the team's approved one is kept over past work, and past work over our generated output.</p>
          </Card>
        </div>
      </div>
      <h2 className="mt-10 mb-4 text-lg font-semibold">By client</h2>
      <ErrorNotice error={contents.error} />
      {!clients.length && contents.data && <Empty>Nothing in the bank yet.</Empty>}
      <div className="space-y-6">
        {clients.map((c) => <ClientCard key={c.code || "-"} client={c} />)}
      </div>
    </>
  );
}

/** Standing, round, date and note: the fields every addition and correction asks. */
function SourceInputs<S extends string>({ value, onChange, choices }: {
  value: { standing: S; round: string; date: string; note: string };
  onChange: (v: { standing: S; round: string; date: string; note: string }) => void;
  choices: { value: S; label: string }[];
}) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Standing">
        <Select value={value.standing} onChange={(e) => onChange({ ...value, standing: e.target.value as S })}>
          <option value="">Choose…</option>
          {choices.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
        </Select>
      </Field>
      <Field label="Round" hint="e.g. 2026 or 2026-2029">
        <Input value={value.round} onChange={(e) => onChange({ ...value, round: e.target.value })} />
      </Field>
      <Field label="Date" hint="when the work was done, as known">
        <Input value={value.date} placeholder="YYYY-MM-DD" onChange={(e) => onChange({ ...value, date: e.target.value })} />
      </Field>
      <Field label="Note">
        <Input value={value.note} onChange={(e) => onChange({ ...value, note: e.target.value })} />
      </Field>
    </div>
  );
}

function AddWorkbooks({ ingest }: { ingest: ReturnType<typeof useIngest> }) {
  const [files, setFiles] = useState<File[]>([]);
  const [source, setSource] = useState<SourceFields>(blank);
  return (
    <Card title="Add workbooks">
      <div className="space-y-4 text-sm">
        <p className="text-zinc-600 dark:text-zinc-400">
          A folder (subfolders are read too) or single workbooks. A workbook added again under the same path replaces its earlier version.
        </p>
        <div className="flex flex-wrap gap-3">
          <label className={linkButton()}>
            Choose a folder…
            {/* @ts-expect-error webkitdirectory is not in React's types */}
            <input type="file" className="sr-only" webkitdirectory="" multiple onChange={(e) => setFiles(pick(e.target.files))} />
          </label>
          <label className={linkButton()}>
            Choose workbooks…
            <input type="file" className="sr-only" accept=".xlsx" multiple onChange={(e) => setFiles(pick(e.target.files))} />
          </label>
        </div>
        {files.length > 0 && <p>{files.length} workbook(s) chosen{files.length <= 6 && `: ${files.map((f) => f.name).join(", ")}`}</p>}
        <SourceInputs value={source} onChange={setSource} choices={STANDINGS} />
        <ErrorNotice error={ingest.error} />
        <Button disabled={!files.length || !source.standing} busy={ingest.isPending}
                onClick={() => ingest.mutate({ files, ...source }, { onSuccess: () => setFiles([]) })}>
          Add to the bank
        </Button>
      </div>
    </Card>
  );
}

function AddList({ clients }: { clients: string[] }) {
  const { listTabs, addList } = useBankActions();
  const [file, setFile] = useState<File | null>(null);
  const [client, setClient] = useState("");
  const [tabs, setTabs] = useState<string[]>([]);
  const [source, setSource] = useState({ standing: "" as ListStanding, round: "", date: "", note: "" });
  const offered = listTabs.data?.tabs ?? [];
  const choose = (f: File | null) => {
    setFile(f);
    setTabs([]);
    listTabs.reset();
    addList.reset();
    if (f && f.name.toLowerCase().endsWith(".xlsx")) listTabs.mutate(f);
  };
  return (
    <Card title="Add a category list">
      <div className="space-y-4 text-sm">
        <p className="text-zinc-600 dark:text-zinc-400">
          A client's draft as they sent it, or the team's approved list. It is stored as written; groups and codes (QED) are kept.
        </p>
        <div className="flex flex-wrap items-end gap-3">
          <label className={linkButton()}>
            {file ? file.name : "Choose a list…"}
            <input type="file" className="sr-only" accept=".xlsx,.csv" onChange={(e) => choose(e.target.files?.[0] ?? null)} />
          </label>
          <Field label="Client">
            <Input list="bank-clients" value={client} className="w-32" onChange={(e) => setClient(e.target.value.toUpperCase())} />
            <datalist id="bank-clients">{clients.map((c) => <option key={c} value={c} />)}</datalist>
          </Field>
        </div>
        {offered.length > 1 && (
          <div className="rounded-md border border-zinc-200 p-3 dark:border-zinc-800">
            <div className="mb-2 text-xs text-zinc-500">Tick the tabs with the list: they are read as one. None ticked: the first tab with a list.</div>
            <div className="flex max-h-40 flex-wrap gap-x-5 gap-y-2 overflow-y-auto">
              {offered.map((t) => (
                <Check key={t} label={t} checked={tabs.includes(t)}
                       onChange={(e) => setTabs(e.target.checked ? offered.filter((x) => x === t || tabs.includes(x)) : tabs.filter((x) => x !== t))} />
              ))}
            </div>
          </div>
        )}
        <SourceInputs value={source} onChange={setSource} choices={LIST_STANDINGS} />
        <ErrorNotice error={listTabs.error ?? addList.error} />
        {addList.data && (
          <Notice tone="good">
            Stored: {addList.data.categories} categories{addList.data.groups.length > 0 && ` in ${addList.data.groups.length} groups`}.
          </Notice>
        )}
        <Button disabled={!file || !client || !source.standing} busy={addList.isPending}
                onClick={() => file && addList.mutate({ file, tabs, client, ...source })}>
          Add the list
        </Button>
      </div>
    </Card>
  );
}

function ClientCard({ client: c }: { client: Client }) {
  const [editing, setEditing] = useState(false);
  const title = c.code ? `${c.code}${c.name ? ` · ${c.name}` : ""}` : "Sheets whose code names no client";
  return (
    <Card title={title} actions={c.code && (
      <Button variant="ghost" onClick={() => setEditing(!editing)}>{editing ? "Close" : "Names…"}</Button>
    )}>
      {c.code && !c.name && !editing && (
        <div className="mb-4"><Notice tone="warn">No full name recorded: model calls hide only the code "{c.code}". Add its names.</Notice></div>
      )}
      {editing && <ClientRecord client={c} onDone={() => setEditing(false)} />}
      {c.aliases.length > 0 && !editing && <p className="mb-3 text-xs text-zinc-500">Also written: {c.aliases.join(" · ")}</p>}
      <Section title="Criteria workbooks" empty="No workbook yet.">
        {c.workbooks.map((w) => <WorkbookRow key={w.hash} workbook={w} />)}
      </Section>
      <Section title="Category lists" empty="No list yet.">
        {c.lists.map((l) => <ListRow key={l.id} list={l} />)}
      </Section>
    </Card>
  );
}

function Section({ title, empty, children }: { title: string; empty: string; children: ReactNode[] }) {
  return (
    <div className="mt-2 mb-5 last:mb-0">
      <h3 className="mb-1 text-xs font-semibold tracking-wide text-zinc-500 uppercase">{title}</h3>
      {children.length ? <ul className="divide-y divide-zinc-100 text-sm dark:divide-zinc-800">{children}</ul>
        : <p className="text-sm text-zinc-500">{empty}</p>}
    </div>
  );
}

function ClientRecord({ client: c, onDone }: { client: Client; onDone: () => void }) {
  const { setClient } = useBankActions();
  const [name, setName] = useState(c.name);
  const [aliases, setAliases] = useState(c.aliases.join("; "));
  const [country, setCountry] = useState(c.country ?? "");
  return (
    <div className="mb-5 space-y-3 rounded-md border border-zinc-200 p-3 text-sm dark:border-zinc-800">
      <p className="text-xs text-zinc-500">Every name here is hidden in model calls, and flagged when it appears in another client's workbook.</p>
      <div className="grid gap-3 sm:grid-cols-[2fr_2fr_6rem]">
        <Field label="Full name"><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Other names" hint="separated by ;"><Input value={aliases} onChange={(e) => setAliases(e.target.value)} /></Field>
        <Field label="Country"><Input value={country} placeholder="ET" onChange={(e) => setCountry(e.target.value.toUpperCase())} /></Field>
      </div>
      <ErrorNotice error={setClient.error} />
      <Button busy={setClient.isPending} onClick={() => setClient.mutate(
        { code: c.code, name, aliases: aliases.split(";").map((a) => a.trim()).filter(Boolean), country: country || null },
        { onSuccess: onDone },
      )}>Save the names</Button>
    </div>
  );
}

function SourceLine({ standing, round, date, note }: { standing?: string | null; round?: string | null; date?: string | null; note: string }) {
  return (
    <span className="flex flex-wrap items-center gap-2 text-xs text-zinc-500">
      <StandingBadge standing={standing} />
      {round && <span>round {round}</span>}
      {date && <span>{date}</span>}
      {note && <span className="italic">{note}</span>}
    </span>
  );
}

function grades(w: Workbook) {
  const n: Record<string, number> = {};
  for (const s of w.sheets) n[s.grade ?? "ungraded"] = (n[s.grade ?? "ungraded"] ?? 0) + 1;
  return Object.entries(n);
}

function WorkbookRow({ workbook: w }: { workbook: Workbook }) {
  const { setSource } = useBankActions();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [source, setFields] = useState<SourceFields>({
    standing: (w.standing ?? "") as Standing, round: w.round ?? "", date: w.date ?? "", note: w.note,
  });
  return (
    <li className="py-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="font-medium">{w.name}</div>
          <SourceLine standing={w.standing} round={w.round} date={w.date} note={w.note} />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {grades(w).map(([g, n]) => (
            <Badge key={g} tone={GRADE_TONE[g as keyof typeof GRADE_TONE] ?? "neutral"} title={GRADE_HINT[g]}>{n} {g}</Badge>
          ))}
          <Button variant="ghost" onClick={() => setOpen(!open)}>{open ? "Hide sheets" : `${w.sheets.length} sheets`}</Button>
          <Button variant="ghost" onClick={() => setEditing(!editing)}>Source…</Button>
        </div>
      </div>
      {editing && (
        <div className="mt-3 space-y-3 rounded-md border border-zinc-200 p-3 dark:border-zinc-800">
          <SourceInputs value={source} onChange={setFields} choices={STANDINGS} />
          <ErrorNotice error={setSource.error} />
          <Button disabled={!source.standing} busy={setSource.isPending}
                  onClick={() => setSource.mutate({ hash: w.hash, ...source }, { onSuccess: () => setEditing(false) })}>
            Save the source
          </Button>
          <span className="ml-3 text-xs text-zinc-500">A new standing grades every sheet again.</span>
        </div>
      )}
      {open && <SheetTable sheets={w.sheets} />}
    </li>
  );
}

function SheetTable({ sheets }: { sheets: Workbook["sheets"] }) {
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full border-collapse text-xs">
        <thead>
          <tr className="text-left text-zinc-500">
            <th className="p-1.5">Code</th><th className="p-1.5">Category</th><th className="p-1.5">Group</th>
            <th className="p-1.5">Country</th><th className="p-1.5 text-right">Questions</th><th className="p-1.5">Grade</th>
          </tr>
        </thead>
        <tbody>
          {sheets.map((s) => (
            <tr key={s.name} className="border-t border-zinc-100 align-top dark:border-zinc-800">
              <td className="p-1.5 whitespace-nowrap tabular-nums">{s.code ?? s.name}</td>
              <td className="p-1.5">{s.description}</td>
              <td className="p-1.5 text-zinc-500">{s.group ?? "–"}</td>
              <td className="p-1.5 text-zinc-500">{s.country ?? "–"}</td>
              <td className="p-1.5 text-right tabular-nums">{s.questions}</td>
              <td className="p-1.5">
                {s.grade && <Badge tone={GRADE_TONE[s.grade as keyof typeof GRADE_TONE] ?? "neutral"} title={s.reasons.join("; ") || GRADE_HINT[s.grade]}>{s.grade}</Badge>}
                {s.reasons.length > 0 && <div className="mt-0.5 text-zinc-500">{s.reasons.join("; ")}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ListRow({ list: l }: { list: List }) {
  const { setListSource, removeList } = useBankActions();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [source, setFields] = useState({
    standing: l.standing as ListStanding, round: l.round ?? "", date: l.date ?? "", note: l.note,
  });
  return (
    <li className="py-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="font-medium">{l.name}{l.tabs.length > 0 && <span className="font-normal text-zinc-500"> / {l.tabs.join(" + ")}</span>}</div>
          <SourceLine standing={l.standing} round={l.round} date={l.date} note={l.note} />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="ghost" onClick={() => setOpen(!open)}>{open ? "Hide" : `${l.categories} categories`}</Button>
          <Button variant="ghost" onClick={() => setEditing(!editing)}>Source…</Button>
        </div>
      </div>
      {editing && (
        <div className="mt-3 space-y-3 rounded-md border border-zinc-200 p-3 dark:border-zinc-800">
          <SourceInputs value={source} onChange={setFields} choices={LIST_STANDINGS} />
          <ErrorNotice error={setListSource.error ?? removeList.error} />
          <div className="flex flex-wrap items-center gap-3">
            <Button disabled={!source.standing} busy={setListSource.isPending}
                    onClick={() => setListSource.mutate({ id: l.id, ...source }, { onSuccess: () => setEditing(false) })}>
              Save the source
            </Button>
            <Button variant="danger" busy={removeList.isPending}
                    onClick={() => confirm(`Take ${l.name} out of the bank? Add the file again to bring it back.`) && removeList.mutate(l.id)}>
              Take it out of the bank
            </Button>
          </div>
        </div>
      )}
      {open && <ListItems id={l.id} />}
    </li>
  );
}

function ListItems({ id }: { id: number }) {
  const items = useListItems(id);
  if (items.error) return <ErrorNotice error={items.error} />;
  const rows = items.data?.items ?? [];
  let group: string | null | undefined;
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full border-collapse text-xs">
        <thead>
          <tr className="text-left text-zinc-500">
            <th className="w-12 p-1.5">#</th><th className="p-1.5">Category</th><th className="p-1.5">Sub-categories</th><th className="p-1.5">Codes</th>
          </tr>
        </thead>
        <tbody>
          {rows.flatMap((d) => {
            const head = d.group !== group ? (group = d.group, [
              <tr key={`g-${d.id}`}><td colSpan={4} className="bg-zinc-100 p-1.5 font-semibold dark:bg-zinc-800">{d.group || "–"}</td></tr>,
            ]) : [];
            return [...head, (
              <tr key={d.id} className="border-t border-zinc-100 align-top dark:border-zinc-800">
                <td className="p-1.5 tabular-nums text-zinc-500">{d.id}</td>
                <td className="p-1.5">{d.description}</td>
                <td className={cx("p-1.5", "text-zinc-600 dark:text-zinc-400")}>{d.sub_categories.join(" · ")}</td>
                <td className="p-1.5 whitespace-nowrap text-zinc-500">{(d.codes ?? []).join(", ")}</td>
              </tr>
            )];
          })}
        </tbody>
      </table>
    </div>
  );
}
