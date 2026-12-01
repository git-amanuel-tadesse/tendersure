/** The job's criteria, as a conversation (spec 22 D): the team writes, the agent works on the draft and
 * replies with what it changed and where; the workbook beside it shows the current version. Click a row to
 * point the next message at it. Every reply can be undone; the workbook is written when the team says so. The
 * job starts from the meeting draft (the criteria drafted with the client) and what the team wants from it. */
import { fileUrl, type Schemas } from "@tendersure/api-client";
import { createFileRoute } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import { Chat, keepAuthor, type Pin, readAuthor } from "../components/Chat";
import { JobPanel } from "../components/JobPanel";
import { UploadButton } from "../components/UploadButton";
import { Badge, Button, Card, cx, Empty, ErrorNotice, Field, Input, Notice, Select, Spinner, Textarea } from "../components/ui";
import {
  type AgentExport, isRunning, keys, useAgent, useAgentActions, useAgentSheet, useBankContents,
  useExercise, useJob, useLatestJob,
} from "../lib/api";

export const Route = createFileRoute("/exercises/$exerciseId/criteria")({ component: CriteriaPage });

function CriteriaPage() {
  const { exerciseId } = Route.useParams();
  const agent = useAgent(exerciseId);
  const [selected, setSelected] = useState<string | null>(null);
  const [pins, setPins] = useState<Pin[]>([]);
  if (agent.error) return <ErrorNotice error={agent.error} />;
  if (!agent.data) return <Spinner />;
  if (!agent.data.started) return <StartDraft exerciseId={exerciseId} />;
  const st = agent.data;
  const code = selected ?? st.sheets[0]?.code ?? null;
  const pin = (p: Pin) => setPins((xs) => (xs.some((x) => x.key === p.key) ? xs : [...xs, p]));
  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <Conversation exerciseId={exerciseId} state={st} pins={pins} setPins={setPins} onSheet={setSelected} />
      <Workbook exerciseId={exerciseId} state={st} code={code} onSelect={setSelected} onPin={pin} />
    </div>
  );
}

// --- starting the draft: the meeting draft and what the team wants from it ----------------------------------

function StartDraft({ exerciseId }: { exerciseId: string }) {
  const ex = useExercise(exerciseId).data;
  const bank = useBankContents().data;
  const { start, draftTabs } = useAgentActions(exerciseId);
  const latest = useLatestJob(exerciseId, "agent-start").data;
  const jobId = start.data?.id ?? (isRunning(latest) ? latest?.id : undefined);
  const lists = (bank?.clients.find((c) => c.code === ex?.client)?.lists ?? []).filter((l) => l.standing === "approved");
  const [listId, setListId] = useState<number | "">("");
  const chosen = listId === "" ? lists[lists.length - 1]?.id : listId;
  const drafts = (ex?.files ?? []).filter((f) => f.path.startsWith("uploads/") && /\.xlsx$/i.test(f.path));
  const [draft, setDraft] = useState("");
  const [tabs, setTabs] = useState<Record<string, string>>({});
  const [message, setMessage] = useState("");
  const [author, setAuthor] = useState(readAuthor);
  const proposal = draftTabs.data?.draft === draft ? draftTabs.data : null;
  const pickDraft = (path: string) => {
    setDraft(path);
    setTabs({});
    draftTabs.reset();
    if (path && chosen) draftTabs.mutate({ draft: path, list_id: chosen }, { onSuccess: (d) => setTabs(Object.fromEntries(d.groups.map((g) => [g.group, g.tab]))) });
  };
  const ready = !!chosen && (!draft || !!proposal);
  return (
    <Card title="Start the draft">
      <div className="space-y-5 text-sm">
        <p className="text-zinc-600 dark:text-zinc-400">
          Upload the criteria the team drafted with the client and say what you want from it. The first version is the
          draft as it is; then the agent works on your request, looking at past work in the bank first and at the web
          when the bank has no answer.
        </p>
        {lists.length ? (
          <Field label="Category list">
            <Select value={chosen ?? ""} onChange={(e) => { setListId(e.target.value ? Number(e.target.value) : ""); setDraft(""); draftTabs.reset(); }}>
              {lists.map((l) => <option key={l.id} value={l.id}>{l.name}{l.round ? ` · round ${l.round}` : ""} · {l.categories} categories</option>)}
            </Select>
          </Field>
        ) : (
          <Notice tone="warn">
            Criteria are written per category, so the category list comes first: the bank has no approved list for {ex?.client}
            yet. Agree it in step 1, then add the approved list on the Bank page.
          </Notice>
        )}
        <div className="flex flex-wrap items-end gap-3">
          <Field label="The meeting draft">
            <Select value={draft} onChange={(e) => pickDraft(e.target.value)} className="min-w-72">
              <option value="">No meeting draft: start from past work in the bank</option>
              {drafts.map((f) => <option key={f.path} value={f.path}>{f.path.replace("uploads/", "")}</option>)}
            </Select>
          </Field>
          <UploadButton exerciseId={exerciseId} label="Upload the draft…" accept=".xlsx" onUploaded={(f) => pickDraft(f.path)} />
        </div>
        <ErrorNotice error={draftTabs.error} />
        {draftTabs.isPending && <Spinner />}
        {proposal && (
          <div className="rounded-md border border-zinc-200 dark:border-zinc-800">
            <div className="border-b border-zinc-200 px-3 py-2 text-xs text-zinc-500 dark:border-zinc-800">
              Each group of categories takes one tab of the draft. Check the ones marked; a single category can take another
              tab later, by asking the agent.
            </div>
            <table className="w-full border-collapse text-sm">
              <tbody>
                {proposal.groups.map((g) => (
                  <tr key={g.group} className="border-t border-zinc-100 align-top first:border-t-0 dark:border-zinc-800">
                    <td className="p-2">
                      <div className="font-medium">{g.group || "(no group)"}</div>
                      <div className="text-xs text-zinc-500">{g.categories.length} categories</div>
                    </td>
                    <td className="p-2">
                      <Select value={tabs[g.group] ?? g.tab} onChange={(e) => setTabs({ ...tabs, [g.group]: e.target.value })}>
                        {proposal.tabs.map((t) => <option key={t} value={t}>{t}</option>)}
                      </Select>
                      <div className="mt-1 text-xs text-zinc-500">
                        {!g.sure && (tabs[g.group] ?? g.tab) === g.tab && <Badge tone="warn">check</Badge>} {g.why}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Field label="What do you want from this draft?" hint="The agent works on it as soon as the draft is in.">
          <Textarea rows={4} value={message} onChange={(e) => setMessage(e.target.value)}
                    placeholder="e.g. Keep the questions as they are, take the marks from our past work for this kind of client, and add what an Ethiopian supplier needs for the engineering categories." />
        </Field>
        <div className="flex flex-wrap items-center gap-3">
          <Input className="w-40" placeholder="Your name" value={author} onChange={(e) => setAuthor(e.target.value)} />
          <Button disabled={!ready} busy={start.isPending || !!jobId}
                  onClick={() => { keepAuthor(author); chosen && start.mutate({ list_id: chosen, draft: draft || null, tabs, message, author }); }}>
            Start
          </Button>
        </div>
        <ErrorNotice error={start.error} />
        {jobId && <JobPanel jobId={jobId} refresh={[keys.agent(exerciseId)]} />}
      </div>
    </Card>
  );
}

// --- the conversation ----------------------------------------------------------------------------------------

function Conversation({ exerciseId, state, pins, setPins, onSheet }: {
  exerciseId: string; state: Schemas["AgentState"]; pins: Pin[]; setPins: (p: Pin[]) => void; onSheet: (code: string) => void;
}) {
  const { send, undo, exportBook } = useAgentActions(exerciseId);
  const latest = useLatestJob(exerciseId, "agent").data;
  const [jobId, setJobId] = useState<string | undefined>();
  const running = useJob(jobId ?? (isRunning(latest) ? latest?.id : undefined), [keys.agent(exerciseId)]).data;
  const busy = isRunning(running) || send.isPending;
  const exportJob = useJob(exportBook.data?.id, [keys.exercise(exerciseId)]).data;
  const written = exportJob?.status === "done" ? (exportJob.result as AgentExport) : null;
  const canUndo = state.versions.some((v) => v < state.version);
  const header = (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 px-4 py-2 dark:border-zinc-800">
        <span className="text-sm text-zinc-500">Version {state.version}</span>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="ghost" disabled={!canUndo || busy} busy={undo.isPending} onClick={() => undo.mutate()}
                  title="Back to the version before the last reply">Undo</Button>
          <Button variant="secondary" disabled={busy} busy={exportBook.isPending || isRunning(exportJob)}
                  onClick={() => exportBook.mutate()}>Write the workbook</Button>
        </div>
      </div>
      {(written || exportJob?.error || undo.error || exportBook.error) && (
        <div className="space-y-2 border-b border-zinc-200 px-4 py-2 text-sm dark:border-zinc-800">
          {written && (
            <div className="flex flex-wrap items-center gap-2">
              <a className="text-accent-700 hover:underline" href={fileUrl(exerciseId, written.workbook)}>
                {written.workbook.replace("builds/", "")}
              </a>
              <span className="text-zinc-500">version {written.version}</span>
              <Badge tone={written.errors ? "bad" : "good"}>{written.errors} errors</Badge>
              <Badge tone={written.warnings ? "warn" : "neutral"}>{written.warnings} warnings</Badge>
            </div>
          )}
          {exportJob?.error && <Notice tone="bad">{exportJob.error}</Notice>}
          <ErrorNotice error={undo.error ?? exportBook.error} />
        </div>
      )}
    </>
  );
  return (
    <Chat header={header} messages={state.messages} running={running} pins={pins} setPins={setPins} unit="sheets"
          onPick={onSheet} sendBusy={send.isPending} sendError={send.error}
          placeholder="Tell the agent what to change, for every sheet or the ones you clicked. Ctrl+Enter sends."
          onSend={(text, author, done) => send.mutate({ text, author }, { onSuccess: (j) => { setJobId(j.id); done(); } })} />
  );
}

// --- the workbook ----------------------------------------------------------------------------------------------

function Workbook({ exerciseId, state, code, onSelect, onPin }: {
  exerciseId: string; state: Schemas["AgentState"]; code: string | null; onSelect: (c: string) => void; onPin: (p: Pin) => void;
}) {
  const [filter, setFilter] = useState("");
  const lastReply = [...state.messages].reverse().find((m) => m.role === "agent");
  const touched = useMemo(() => new Set((lastReply?.changes ?? []).map((c) => c.sheet)), [lastReply]);
  const shown = state.sheets.filter((s) => !filter || `${s.number} ${s.description} ${s.group ?? ""}`.toLowerCase().includes(filter.toLowerCase()));
  return (
    <div className="grid gap-4 lg:grid-cols-[16rem_minmax(0,1fr)]">
      <div className="rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
        <div className="border-b border-zinc-200 p-2 dark:border-zinc-800">
          <Input className="w-full" placeholder={`Find in ${state.sheets.length} sheets`} value={filter} onChange={(e) => setFilter(e.target.value)} />
        </div>
        <ul className="max-h-[70vh] overflow-y-auto text-sm">
          {shown.map((s) => (
            <li key={s.code}>
              <button onClick={() => onSelect(s.code)} title={s.source}
                      className={cx("flex w-full items-start gap-2 px-3 py-1.5 text-left hover:bg-zinc-50 dark:hover:bg-zinc-800",
                                    s.code === code && "bg-zinc-100 dark:bg-zinc-800")}>
                <span className="w-7 shrink-0 tabular-nums text-zinc-500">{s.number}</span>
                <span className="min-w-0 flex-1">
                  <span className="line-clamp-2">{s.description}</span>
                  <span className="flex gap-1 pt-0.5">
                    {s.total !== 100 && <Badge tone="bad">{s.total}</Badge>}
                    {s.findings > 0 && <Badge tone="warn">{s.findings}</Badge>}
                    {touched.has(s.code) && <Badge tone="accent">changed</Badge>}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>
      {code ? <SheetView exerciseId={exerciseId} code={code} onPin={onPin} /> : <Empty>No sheet.</Empty>}
    </div>
  );
}

function SheetView({ exerciseId, code, onPin }: { exerciseId: string; code: string; onPin: (p: Pin) => void }) {
  const sheet = useAgentSheet(exerciseId, code);
  if (sheet.error) return <ErrorNotice error={sheet.error} />;
  if (!sheet.data) return <Spinner />;
  const s = sheet.data;
  const number = Number(code.slice(-3));
  let section: string | null | undefined;
  return (
    <div className="min-w-0 rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      <div className="border-b border-zinc-200 px-4 py-2 dark:border-zinc-800">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <button className="text-left font-medium hover:underline" title="Point the next message at this sheet"
                  onClick={() => onPin({ key: code, label: `Sheet ${number}`, ref: `sheet ${number}` })}>{code}: {s.description}</button>
          <Badge tone={s.total === 100 ? "good" : "bad"}>total {s.total}</Badge>
        </div>
        <div className="mt-0.5 text-xs text-zinc-500">{s.group && `${s.group} · `}copied from {s.source}</div>
      </div>
      <div className="max-h-[70vh] overflow-auto">
        <table className="w-full border-collapse text-xs">
          <thead className="sticky top-0 bg-white text-left text-zinc-500 dark:bg-zinc-900">
            <tr>
              <th className="p-1.5">Sub Section</th><th className="p-1.5">Criteria</th><th className="p-1.5 text-right">Marks</th>
              <th className="p-1.5">S/C</th><th className="p-1.5">Type</th><th className="p-1.5">Flags</th>
              <th className="p-1.5">Options (scores)</th><th className="p-1.5">Short name</th><th className="p-1.5">Applies to</th>
            </tr>
          </thead>
          <tbody>
            {s.rows.map((r, i) => {
              if (r.kind !== "question") {
                return <tr key={i} className="border-t border-zinc-200 text-zinc-500 dark:border-zinc-700"><td colSpan={9} className="p-1 text-right italic">{r.kind === "total" ? "Total marks" : "Sub total"}</td></tr>;
              }
              const head = r.section !== section ? (section = r.section, (
                <tr key={`s${i}`}><td colSpan={9} className="bg-zinc-100 p-1.5 font-semibold dark:bg-zinc-800">{r.section}</td></tr>
              )) : null;
              const flags = [r.mandatory && "M", r.attachment && "A", r.compliance_attach && "C", r.eligibility && "E", r.gate_question && "G"].filter(Boolean).join(" ");
              return [head, (
                <tr key={i} onClick={() => onPin({ key: `${code}|${r.criteria}`, ref: `sheet ${number}, question “${r.criteria}”`,
                                                   label: `Sheet ${number}: ${(r.criteria ?? "").slice(0, 50)}` })}
                    title="Click to point the next message at this question"
                    className={cx("cursor-pointer border-t border-zinc-100 align-top hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/60",
                                  r.changed && "bg-amber-50 dark:bg-amber-900/20")}>
                  <td className="p-1.5 text-zinc-500">{r.sub_section}</td>
                  <td className="p-1.5">{r.criteria}</td>
                  <td className="p-1.5 text-right tabular-nums">{r.marks ?? ""}</td>
                  <td className="p-1.5 text-zinc-500">{r.system != null ? "S" : r.compliance != null ? "C" : ""}</td>
                  <td className="p-1.5 tabular-nums">{r.answer_type ?? ""}</td>
                  <td className="p-1.5 text-zinc-500">{flags}</td>
                  <td className="p-1.5 text-zinc-500">{r.options}{r.option_scores && ` (${r.option_scores})`}</td>
                  <td className="p-1.5 text-zinc-500">{r.archive_short_name}{r.acronym && ` · ${r.acronym}`}</td>
                  <td className="p-1.5 text-zinc-500">{r.applies_to}</td>
                </tr>
              )];
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
