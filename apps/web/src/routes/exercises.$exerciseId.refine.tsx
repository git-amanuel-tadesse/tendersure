/** Step 1 of a job, the category list (spec 22 D): the client's draft read as written (one tab, or several read
 * as one draft, spec 18), then a conversation with the agent that refines it - past approved lists first, the
 * web when they have no answer - until the client approves it; the approved list goes to the bank and the
 * criteria (step 2) are written for it. */
import { fileUrl, type Inputs, type Schemas } from "@tendersure/api-client";
import { createFileRoute, Link } from "@tanstack/react-router";
import { type ReactNode, useMemo, useState } from "react";
import { BriefBox } from "../components/BriefBox";
import { keepAuthor, type Pin, readAuthor, rich, Step } from "../components/Chat";
import { JobPanel } from "../components/JobPanel";
import { Badge, Button, Card, Check, cx, ErrorNotice, Field, Input, Notice, Select, Spinner, Textarea } from "../components/ui";
import { UploadButton } from "../components/UploadButton";
import {
  isRunning, keys, useExercise, useJob, useLatestJob, useList, useListActions, useListVersion, useRefine,
  useRefineActions,
} from "../lib/api";

export const Route = createFileRoute("/exercises/$exerciseId/refine")({ component: DraftPage });

const same = (a: string[], b: string[]) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());

function DraftPage() {
  const { exerciseId } = Route.useParams();
  const state = useRefine(exerciseId);
  const list = useList(exerciseId);
  if (state.error) return <ErrorNotice error={state.error} />;
  if (list.error) return <ErrorNotice error={list.error} />;
  if (!state.data || !list.data) return null;
  const draft = state.data.draft ?? null;
  if (list.data.started) return <ListConversation exerciseId={exerciseId} state={list.data} draft={draft} />;
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="min-w-0 space-y-6">
        <DraftStep exerciseId={exerciseId} draft={draft} />
        {draft && <StartList exerciseId={exerciseId} draft={draft} />}
        {draft && <DraftRows draft={draft} />}
      </div>
      <Brief exerciseId={exerciseId} />
    </div>
  );
}

function Brief({ exerciseId }: { exerciseId: string }) {
  return (
    <aside className="lg:sticky lg:top-16 lg:self-start">
      <div className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
        <BriefBox exerciseId={exerciseId} />
      </div>
    </aside>
  );
}

// --- starting the conversation: the client's draft and what the team wants from it ---------------------------

function StartList({ exerciseId, draft }: { exerciseId: string; draft: Schemas["DraftState"] }) {
  const { start } = useListActions(exerciseId);
  const latest = useLatestJob(exerciseId, "list-start").data;
  const jobId = start.data?.id ?? (isRunning(latest) ? latest?.id : undefined);
  const [message, setMessage] = useState("");
  const [author, setAuthor] = useState(readAuthor);
  return (
    <Card title="Work on the list with the agent">
      <div className="space-y-3 text-sm">
        <p className="text-zinc-600 dark:text-zinc-400">
          The first version is the draft below, as written ({draft.drafts.length} rows). Say what you and the client want;
          the agent looks at past approved lists in the bank first, and at the web when they have no answer.
        </p>
        <Field label="What do you want from this draft?" hint="The agent works on it as soon as the list is in.">
          <Textarea rows={4} value={message} onChange={(e) => setMessage(e.target.value)}
                    placeholder="e.g. Where a past approved list has the same category, use its wording and groups; merge repeated lines; capitalise every word except small ones." />
        </Field>
        <div className="flex flex-wrap items-center gap-3">
          <Input className="w-40" placeholder="Your name" value={author} onChange={(e) => setAuthor(e.target.value)} />
          <Button busy={start.isPending || !!jobId} onClick={() => { keepAuthor(author); start.mutate({ message, author }); }}>
            Start
          </Button>
        </div>
        <ErrorNotice error={start.error} />
        {jobId && <JobPanel jobId={jobId} refresh={[keys.list(exerciseId)]} />}
      </div>
    </Card>
  );
}

// --- the conversation, reviewed by version ------------------------------------------------------------------------

type Msg = Schemas["MessageOut"];
type Entry =
  | { kind: "start"; version: number; text: string; at: string; undone?: boolean }
  | { kind: "reply"; version: number; reply: Msg; request?: Msg; undone?: boolean }
  | { kind: "failed"; request: Msg; why: Msg }
  | { kind: "waiting"; request: Msg }
  | { kind: "note"; text: string };

/** The conversation as a timeline: each version (the draft, each reply that changed or answered something), the
 * requests the AI could not answer, and notes (undo, approval). */
function timeline(messages: Msg[]): Entry[] {
  const out: Entry[] = [];
  const answered = new Set(messages.map((m) => m.answers).filter(Boolean));
  const requests = new Map(messages.filter((m) => m.role === "team").map((m) => [m.id, m]));
  let lastTeam: Msg | undefined;
  for (const m of messages) {
    if (m.role === "team") {
      lastTeam = m;
      if (!answered.has(m.id)) out.push({ kind: "waiting", request: m });
    } else if (m.role === "agent") {
      out.push({ kind: "reply", version: m.version, reply: m, request: (m.answers && requests.get(m.answers)) || lastTeam });
    } else if (m.error) {
      const req = (m.answers && requests.get(m.answers)) || lastTeam;
      if (req) out.push({ kind: "failed", request: req, why: m });
    } else if (m.text.startsWith("List started")) {
      out.push({ kind: "start", version: m.version, text: m.text, at: m.at });
    } else {
      const back = /^Undone: back to version (\d+)/.exec(m.text);
      if (back) {                                     // every version made since that one is undone
        for (const e of out) if ((e.kind === "reply" || e.kind === "start") && e.version > Number(back[1])) e.undone = true;
      }
      out.push({ kind: "note", text: m.text });
    }
  }
  return out;
}

function ListConversation({ exerciseId, state, draft }: {
  exerciseId: string; state: Schemas["ListState"]; draft: Schemas["DraftState"] | null;
}) {
  const { send, undo, approve, start } = useListActions(exerciseId);
  const latest = useLatestJob(exerciseId, "list").data;
  const [jobId, setJobId] = useState<string | undefined>();
  const running = useJob(jobId ?? (isRunning(latest) ? latest?.id : undefined), [keys.list(exerciseId)]).data;
  const restart = useJob(start.data?.id, [keys.list(exerciseId)]).data;
  const working = isRunning(running) || send.isPending || isRunning(restart);
  const entries = useMemo(() => timeline(state.messages), [state.messages]);
  // An entry is chosen by its own key: a reply that changed nothing (an answer, a question) keeps the version
  // number of the one before it, so the version alone cannot say which reply to show.
  const [picked, setPicked] = useState<string | null>(null);
  const keyOf = (e: Entry) => (e.kind === "reply" ? e.reply.id : e.kind === "start" ? `start-${e.version}` : "");
  // shown first: the newest entry of the current version (after an undo, not the undone ones)
  const newest = [...entries].reverse().find((e) => (e.kind === "reply" || e.kind === "start") && e.version === state.version);
  const chosen = entries.find((e) => keyOf(e) === picked) ?? newest;
  const selected = chosen && (chosen.kind === "reply" || chosen.kind === "start") ? chosen.version : state.version;
  const [pins, setPins] = useState<Pin[]>([]);
  const [text, setText] = useState("");
  const [author, setAuthor] = useState(readAuthor);
  const [again, setAgain] = useState(false);
  const pin = (p: Pin) => setPins((xs) => (xs.some((x) => x.key === p.key) ? xs : [...xs, p]));
  const submit = () => {
    if (!text.trim() || working) return;
    const body = (pins.length ? `About ${pins.map((p) => p.ref).join("; ")}:\n` : "") + text.trim();
    keepAuthor(author);
    send.mutate({ text: body, author }, { onSuccess: (j) => { setJobId(j.id); setText(""); setPins([]); setPicked(null); } });
  };
  return (
    <div className="grid gap-6 lg:grid-cols-[15rem_minmax(0,1fr)_19rem]">
      <aside className="space-y-1">
        <div className="mb-2 text-xs font-semibold tracking-wider text-zinc-500 uppercase">Versions</div>
        {entries.map((e, i) => (
          <TimelineEntry key={i} e={e} current={state.version}
                         isSelected={!!chosen && keyOf(e) === keyOf(chosen)}
                         onSelect={() => setPicked(keyOf(e))} onRetry={(t) => setText(t)} working={working && i === entries.length - 1} />
        ))}
        <div className="space-y-2 border-t border-zinc-200 pt-3 dark:border-zinc-800">
          <Button variant="ghost" disabled={!state.versions.some((v) => v < state.version) || working} busy={undo.isPending}
                  onClick={() => undo.mutate(undefined, { onSuccess: () => setPicked(null) })}>Undo the last version</Button>
          <ApproveButton approved={state.approved?.version === state.version} busy={approve.isPending}
                         onApprove={(round) => approve.mutate({ round })} />
          {state.approved && (
            <div className="space-y-1 text-xs">
              <Badge tone="good">v{state.approved.version} approved · {state.approved.round}</Badge>
              <div className="flex flex-col gap-1">
                <a className="text-accent-700 hover:underline" href={fileUrl(exerciseId, state.approved.file)}>The approved list (.xlsx)</a>
                <Link to="/exercises/$exerciseId/criteria" params={{ exerciseId }} className="text-accent-700 hover:underline">Next: 2. Criteria →</Link>
              </div>
            </div>
          )}
          <ErrorNotice error={approve.error ?? undo.error} />
          <button className="text-xs text-zinc-500 hover:underline" onClick={() => setAgain(!again)}>Start again from the client's draft…</button>
        </div>
      </aside>

      <main className="min-w-0 space-y-4">
        {again && (
          <div className="space-y-3 rounded-lg border border-zinc-200 p-3 dark:border-zinc-800">
            <DraftStep exerciseId={exerciseId} draft={draft} />
            {draft && (
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <Button variant="secondary" busy={start.isPending || isRunning(restart)}
                        onClick={() => start.mutate({ message: "", author: readAuthor() }, { onSuccess: () => { setAgain(false); setPicked(null); } })}>
                  Start again from this draft
                </Button>
                <span className="text-xs text-zinc-500">A new version; earlier versions stay, so it can be undone.</span>
              </div>
            )}
            <ErrorNotice error={start.error} />
          </div>
        )}
        {working && running && (
          <div className="rounded-lg border border-sky-200 bg-sky-50 p-3 text-sm dark:border-sky-900 dark:bg-sky-950/40">
            <div className="mb-1 flex items-center gap-2 font-medium"><Spinner /> Working on your request…</div>
            <ul className="space-y-0.5 font-mono text-xs text-zinc-500">
              {running.lines.slice(-6).map((l, i) => <li key={i} className="truncate">{l}</li>)}
            </ul>
          </div>
        )}
        {running?.status === "failed" && <Notice tone="bad">{running.error}</Notice>}
        <VersionView key={chosen ? keyOf(chosen) : selected} exerciseId={exerciseId} version={selected}
                     isCurrent={selected === state.version}
                     reply={chosen?.kind === "reply" ? chosen : undefined}
                     start={chosen?.kind === "start" ? chosen : undefined}
                     onPin={pin} />
      </main>

      <aside className="space-y-4 lg:sticky lg:top-16 lg:self-start">
        <details className="rounded-lg border border-zinc-200 bg-white p-3 text-sm dark:border-zinc-800 dark:bg-zinc-900">
          <summary className="cursor-pointer text-xs font-semibold tracking-wider text-zinc-500 uppercase">Client's brief</summary>
          <div className="mt-2"><BriefBox exerciseId={exerciseId} /></div>
        </details>
        <div className="space-y-2 rounded-lg border border-zinc-200 bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900">
          <div className="text-xs font-semibold tracking-wider text-zinc-500 uppercase">Next request</div>
          {pins.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {pins.map((p, i) => (
                <span key={p.key} className="inline-flex items-center gap-1 rounded bg-accent-50 px-2 py-0.5 text-xs text-accent-800 dark:bg-accent-800/40 dark:text-accent-100">
                  {p.label}
                  <button aria-label="Remove" className="ml-1 opacity-60 hover:opacity-100" onClick={() => setPins(pins.filter((_, j) => j !== i))}>×</button>
                </span>
              ))}
            </div>
          )}
          <Textarea rows={6} className="w-full" value={text} onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit(); } }}
                    placeholder="What should change next? Click categories to point at them. Ctrl+Enter sends." />
          <ErrorNotice error={send.error} />
          <div className="flex items-center justify-between gap-2">
            <Input className="w-32" placeholder="Your name" value={author} onChange={(e) => setAuthor(e.target.value)} />
            <Button disabled={!text.trim() || working} busy={working} onClick={submit}>Send</Button>
          </div>
        </div>
      </aside>
    </div>
  );
}

function TimelineEntry({ e, current, isSelected, onSelect, onRetry, working }: {
  e: Entry; current: number; isSelected: boolean; onSelect: () => void; onRetry: (text: string) => void; working: boolean;
}) {
  const undone = (e.kind === "reply" || e.kind === "start") && !!e.undone;
  const box = (v: number) => cx("w-full rounded-md px-3 py-2 text-left text-sm",
    isSelected ? "bg-zinc-200 dark:bg-zinc-800" : "hover:bg-zinc-100 dark:hover:bg-zinc-900", (undone || v > current) && "opacity-50");
  const tag = (v: number) => (v === current && !undone ? <Badge tone="accent">current</Badge>
    : undone || v > current ? <Badge>undone</Badge> : null);
  if (e.kind === "start") return (
    <button className={box(e.version)} onClick={onSelect}>
      <div className="flex items-center gap-2 font-medium">v{e.version} · the client's draft {tag(e.version)}</div>
      <div className="line-clamp-2 text-xs text-zinc-500">{e.text.replace(/^List started from the client's draft /, "").split(":")[0]}</div>
    </button>
  );
  if (e.kind === "reply") {
    const asks = !e.reply.changes.length && e.reply.text.trim().endsWith("?");
    return (
    <button className={box(e.version)} onClick={onSelect}>
      <div className="flex items-center gap-2 font-medium">
        {e.reply.changes.length ? <>v{e.version} · {e.reply.changes.length} changes {tag(e.version)}</>
          : asks ? <span className="text-sky-500">The agent asks a question</span>
          : <span>An answer, nothing changed</span>}
      </div>
      {e.request && <div className="line-clamp-2 text-xs text-zinc-500">{e.request.text}</div>}
      <div className="text-[11px] text-zinc-400">{e.request?.author || "team"} · {e.reply.at.slice(5, 16)}</div>
    </button>
    );
  }
  if (e.kind === "failed") return (
    <div className="rounded-md px-3 py-2 text-xs">
      <div className="text-red-500">Not answered · {e.why.at.slice(11, 16)}</div>
      <div className="line-clamp-1 text-zinc-500" title={e.why.text}>{e.request.text}</div>
      <button className="text-accent-700 hover:underline" onClick={() => onRetry(e.request.text)}>Send again</button>
    </div>
  );
  if (e.kind === "waiting") return working ? (
    <div className="flex items-start gap-2 rounded-md px-3 py-2 text-xs text-zinc-500">
      <Spinner /><span className="line-clamp-2">Working on: {e.request.text}</span>
    </div>
  ) : (                                               // no reply and nothing working: it was cut off
    <div className="rounded-md px-3 py-2 text-xs">
      <div className="text-red-500">Not answered · {e.request.at.slice(11, 16)}</div>
      <div className="line-clamp-1 text-zinc-500">{e.request.text}</div>
      <button className="text-accent-700 hover:underline" onClick={() => onRetry(e.request.text)}>Send again</button>
    </div>
  );
  return <div className="px-3 py-1 text-[11px] text-zinc-400">{e.text}</div>;
}

function ApproveButton({ approved, busy, onApprove }: { approved: boolean; busy: boolean; onApprove: (round: string) => void }) {
  const [open, setOpen] = useState(false);
  const [round, setRound] = useState("");
  if (approved) return null;
  return (
    <div className="relative">
      <Button busy={busy} onClick={() => setOpen(!open)}>Approve this version…</Button>
      {open && (
        <div className="absolute left-0 z-30 mt-2 w-64 space-y-2 rounded-lg border border-zinc-200 bg-white p-3 text-sm shadow-lg dark:border-zinc-700 dark:bg-zinc-900">
          <div className="font-medium">The client approved it?</div>
          <Input className="w-full" placeholder="Round, e.g. 2027-2028" value={round} onChange={(e) => setRound(e.target.value)} />
          <Button disabled={!round.trim()} onClick={() => { onApprove(round); setOpen(false); }}>Approve and store in the bank</Button>
        </div>
      )}
    </div>
  );
}

function VersionView({ exerciseId, version, isCurrent, reply, start, onPin }: {
  exerciseId: string; version: number; isCurrent: boolean;
  reply?: Extract<Entry, { kind: "reply" }>; start?: Extract<Entry, { kind: "start" }>; onPin: (p: Pin) => void;
}) {
  const v = useListVersion(exerciseId, version);
  const [whole, setWhole] = useState<boolean | null>(null);
  const [steps, setSteps] = useState(false);
  const changes = reply?.reply.changes ?? [];
  const showWhole = !changes.length || (whole ?? false);      // nothing changed: the list itself
  const items = v.data?.items ?? [];
  const pinOf = (n: string, description: string): Pin | null =>
    isCurrent && /^\d+$/.test(n) ? { key: `c${n}`, label: `Category ${n}: ${description.slice(0, 40)}`, ref: `category ${n} (“${description}”)` } : null;
  const byNumber = new Map(items.map((d) => [d.id, d]));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-lg font-semibold">
          {reply && !changes.length ? (reply.reply.text.trim().endsWith("?") ? "The agent asks" : "The agent's answer")
            : reply ? `What version ${version} changed` : start ? `Version ${version} · the client's draft, as written` : `Version ${version}`}
        </h2>
        {changes.length > 0 && (
          <div className="flex rounded-md border border-zinc-200 text-xs dark:border-zinc-700">
            <button onClick={() => setWhole(false)} className={cx("px-2.5 py-1", !showWhole && "bg-zinc-200 dark:bg-zinc-800")}>Changes only ({changes.length})</button>
            <button onClick={() => setWhole(true)} className={cx("px-2.5 py-1", showWhole && "bg-zinc-200 dark:bg-zinc-800")}>Whole list ({items.length})</button>
          </div>
        )}
      </div>
      {!isCurrent && <Notice tone="warn">An earlier version, shown as it stood. Requests always work on the current version.</Notice>}
      {reply && !changes.length && reply.reply.text.trim().endsWith("?") && (
        <Notice tone="info">Answer it in <b>Next request</b> on the right; nothing changes until you do.</Notice>
      )}
      {reply && (
        <div className="rounded-lg bg-zinc-50 p-3 text-sm dark:bg-zinc-900">
          <div className="whitespace-pre-wrap">{rich(reply.reply.text)}</div>
          {reply.reply.steps.filter((x) => x.tool === "web").map((x, i) => (
            <div key={i} className="mt-2 rounded border border-sky-200 bg-sky-50 px-2 py-1 text-xs dark:border-sky-900 dark:bg-sky-950/40">
              <div className="font-medium text-sky-800 dark:text-sky-200">From the web</div>
              <div className="whitespace-pre-wrap text-zinc-700 dark:text-zinc-300">{x.result}</div>
            </div>
          ))}
          {reply.reply.steps.length > 0 && (
            <button className="mt-2 text-xs text-zinc-500 hover:underline" onClick={() => setSteps(!steps)}>
              {steps ? "Hide" : "What it looked at"} ({reply.reply.steps.length} steps)
            </button>
          )}
          {steps && (
            <ol className="mt-1 max-h-60 space-y-1 overflow-y-auto font-mono text-xs text-zinc-500">
              {reply.reply.steps.map((x, i) => <Step key={i} tool={x.tool} args={x.args} result={x.result} />)}
            </ol>
          )}
        </div>
      )}
      <ErrorNotice error={v.error} />
      {!showWhole ? (
        <div className="space-y-5">
          {byReason(changes).map((g) => (
            <ChangeGroup key={`${g.what}|${g.why}`} group={g}
                         pinFor={(c) => { const now = byNumber.get(c.sheet); return now ? pinOf(c.sheet, now.description) : null; }}
                         onPin={onPin} />
          ))}
        </div>
      ) : (
        <WholeList items={items} pinOf={pinOf} onPin={onPin} />
      )}
    </div>
  );
}

type ChangeOut = Schemas["ChangeOut"];
type Group = { what: string; why: string; changes: ChangeOut[] };

/** Changes that share what was done and why, together, in the order they were made. */
function byReason(changes: ChangeOut[]): Group[] {
  const out: Group[] = [];
  for (const c of changes) {
    const g = out.find((x) => x.what === c.what && x.why === c.why);
    if (g) g.changes.push(c);
    else out.push({ what: c.what, why: c.why, changes: [c] });
  }
  return out;
}

const LABEL: Record<string, string> = {
  reworded: "Reworded", "title case": "Capitalised", "sub-categories": "Sub-categories", removed: "Removed",
  added: "Added", merged: "Merged", split: "Split", moved: "Moved to another group", "group renamed": "Group renamed",
  "groups ordered": "Groups ordered", "individual consultants": "Individual consultants",
};
const SHOWN = 6;

function ChangeGroup({ group, pinFor, onPin }: {
  group: Group; pinFor: (c: ChangeOut) => Pin | null; onPin: (p: Pin) => void;
}) {
  const [all, setAll] = useState(false);
  const rows = all ? group.changes : group.changes.slice(0, SHOWN);
  const tone = group.what === "removed" ? "text-red-500" : group.what === "added" ? "text-emerald-500" : "text-amber-500";
  return (
    <section>
      <div className="mb-1 flex flex-wrap items-baseline gap-x-2">
        <span className={cx("text-sm font-semibold", tone)}>{LABEL[group.what] ?? group.what}</span>
        <span className="text-xs text-zinc-500">{group.changes.length} {group.changes.length === 1 ? "category" : "categories"}</span>
        {group.why && <span className="text-xs text-zinc-500 italic">· {group.why}</span>}
      </div>
      <ul className="divide-y divide-zinc-100 dark:divide-zinc-800/70">
        {rows.map((c, i) => {
          const p = pinFor(c);
          return (
            <li key={i} onClick={() => p && onPin(p)} title={c.question ? `Before: ${c.question}` : undefined}
                className={cx("flex gap-3 py-1.5", p && "cursor-pointer hover:bg-zinc-50 dark:hover:bg-zinc-900")}>
              <span className="w-10 shrink-0 text-right text-xs tabular-nums text-zinc-400">{c.sheet}</span>
              <div className="min-w-0 text-sm"><ChangeBody c={c} /></div>
            </li>
          );
        })}
      </ul>
      {group.changes.length > SHOWN && (
        <button className="mt-1 pl-13 text-xs text-accent-700 hover:underline" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${group.changes.length}`}
        </button>
      )}
    </section>
  );
}

function ChangeBody({ c }: { c: ChangeOut }) {
  if (c.what === "sub-categories") return <SubDiff before={c.question} after={c.detail} />;
  if (c.what === "removed") return <span className="text-zinc-400 line-through">{c.question}</span>;
  if (c.what === "added") return <span className="text-emerald-600 dark:text-emerald-400">{c.detail}</span>;
  if (c.what === "moved" || c.what === "group renamed")
    return <span><span className="text-zinc-400">{c.question}</span> → <span className="font-medium">{c.detail}</span></span>;
  if (c.what === "merged" || c.what === "split") return (
    <span>
      <span className="block text-xs text-zinc-400">{c.question}</span>
      <span>{c.detail}</span>
    </span>
  );
  if (c.question && c.detail) return <WordDiff before={c.question} after={c.detail} />;
  return <span>{c.detail || c.question}</span>;
}

/** The new wording with what changed marked inside it: added words highlighted, removed words small and struck,
 * a word that only changed case underlined. */
function WordDiff({ before, after }: { before: string; after: string }) {
  const a = before.split(/\s+/).filter(Boolean), b = after.split(/\s+/).filter(Boolean);
  const same = (x: string, y: string) => x.toLowerCase() === y.toLowerCase();
  const n = a.length, m = b.length;
  const L = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    L[i][j] = same(a[i], b[j]) ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out: ReactNode[] = [];
  let i = 0, j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && same(a[i], b[j])) {
      out.push(a[i] === b[j] ? <span key={out.length}>{b[j]} </span>
        : <span key={out.length} className="underline decoration-amber-500 decoration-dotted underline-offset-4">{b[j]} </span>);
      i++; j++;
    } else if (j < m && (i >= n || L[i][j + 1] >= L[i + 1][j])) {
      out.push(<span key={out.length} className="rounded bg-amber-400/25 px-0.5">{b[j]}</span>, " ");
      j++;
    } else {
      out.push(<del key={out.length} className="text-xs text-red-400">{a[i]}</del>, " ");
      i++;
    }
  }
  return <span>{out}</span>;
}

/** Sub-categories as chips: kept, removed (struck), added. */
function SubDiff({ before, after }: { before: string; after: string }) {
  const split = (t: string) => t.split(/;\s*/).map((x) => x.trim()).filter(Boolean);
  const was = split(before), now = split(after);
  const key = (x: string) => x.toLowerCase();
  const nowKeys = new Set(now.map(key)), wasKeys = new Set(was.map(key));
  return (
    <span className="flex flex-wrap gap-1">
      {now.map((x) => (
        <span key={`n${x}`} className={cx("rounded px-1.5 py-0.5 text-xs", wasKeys.has(key(x))
          ? "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300" : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300")}>{x}</span>
      ))}
      {was.filter((x) => !nowKeys.has(key(x))).map((x) => (
        <span key={`w${x}`} className="rounded bg-red-500/10 px-1.5 py-0.5 text-xs text-red-400 line-through">{x}</span>
      ))}
    </span>
  );
}

function WholeList({ items, pinOf, onPin }: {
  items: Schemas["ListItemOut"][]; pinOf: (n: string, d: string) => Pin | null; onPin: (p: Pin) => void;
}) {
  if (!items.length) return <Notice tone="warn">The list is empty.</Notice>;
  let group: string | null | undefined;
  return (
    <div className="space-y-1">
      {items.map((d) => {
        const head = d.group !== group ? (group = d.group, (
          <h3 className="pt-4 pb-1 text-xs font-semibold tracking-wider text-zinc-500 uppercase first:pt-0">{d.group || "No group"}</h3>
        )) : null;
        const p = pinOf(d.id, d.description);
        return (
          <div key={d.id}>
            {head}
            <div onClick={() => p && onPin(p)} title={p ? "Click to point the next request at this category" : undefined}
                 className={cx("flex gap-2 py-1.5", p && "cursor-pointer hover:bg-zinc-50 dark:hover:bg-zinc-900")}>
              <span className="w-10 shrink-0 text-right text-xs tabular-nums text-zinc-400">{d.id}</span>
              <span className={cx("mt-1.5 size-1.5 shrink-0 rounded-full", d.changed ? "bg-amber-500" : "bg-transparent")}
                    title={d.changed ? "changed by this version's reply" : undefined} />
              <div className="min-w-0 text-sm">
                {d.description}
                {d.individual && <span className="ml-2"><Badge tone="info">individuals may apply</Badge></span>}
                {d.sub_categories.length > 0 && <div className="text-xs text-zinc-500">{d.sub_categories.join(" · ")}</div>}
                {d.codes.length > 0 && <div className="text-xs text-zinc-500">{d.codes.join(", ")}</div>}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

function DraftStep({ exerciseId, draft }: { exerciseId: string; draft: Schemas["DraftState"] | null }) {
  const ex = useExercise(exerciseId).data;
  const { chooseDraft } = useRefineActions(exerciseId);
  const [file, setFile] = useState(draft?.file ?? "");
  const [sheets, setSheets] = useState<string[]>(draft?.sheets ?? []);
  const uploads = (ex?.files ?? []).filter((f) => f.path.startsWith("uploads/") && /\.(xlsx|csv)$/i.test(f.path));
  const tabsOf = (d: Schemas["DraftState"]) => (d.sheets.length ? d.sheets.join(" + ") : "the first tab with a list");
  const choose = (body: Inputs["ChooseDraft"]) => {
    if (draft) {
      const next = body.file === draft.file ? `${tabsOf({ ...draft, sheets: body.sheets ?? [] })}` : body.file.replace("uploads/", "");
      if (!confirm(`Read ${next} instead of ${draft.file.replace("uploads/", "")} / ${tabsOf(draft)} `
        + `(${draft.drafts.length} rows now)? The current reading is kept in history.`)) return;
    }
    chooseDraft.mutate(body, { onSuccess: (s) => setSheets(s.draft?.sheets ?? []) });
  };
  // Reading the same file again keeps the tabs read last time: a plain re-read never drops a tab.
  const readFile = () => choose({ file, sheets: draft && draft.file === file ? draft.sheets : [] });
  const tabsChanged = !!draft && !same(sheets, draft.sheets);
  return (
    <Card title="The client's draft" actions={draft && <Badge tone="good">{draft.drafts.length} rows read</Badge>}>
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Draft file">
          <Select value={file} onChange={(e) => setFile(e.target.value)} className="min-w-72">
            <option value="">Choose an uploaded file…</option>
            {uploads.map((f) => <option key={f.path} value={f.path}>{f.path.replace("uploads/", "")}</option>)}
          </Select>
        </Field>
        <UploadButton exerciseId={exerciseId} label="Upload a draft…" accept=".xlsx,.csv" onUploaded={(f) => setFile(f.path)} />
        <Button disabled={!file} busy={chooseDraft.isPending} onClick={readFile}>Read the draft</Button>
      </div>
      {draft && draft.file === file && draft.tabs.length > 1 && (
        <TabPicker tabs={draft.tabs} chosen={sheets} onChange={setSheets}
                   hint="Tick every tab with part of the list: they are read as one draft. None ticked: the first tab with a list."
                   action={<Button variant={tabsChanged ? "primary" : "ghost"} disabled={!tabsChanged} busy={chooseDraft.isPending}
                                   onClick={() => choose({ file: draft.file, sheets })}>Read these tabs</Button>} />
      )}
      <div className="mt-3"><ErrorNotice error={chooseDraft.error} /></div>
      {draft && (
        <p className="mt-3 text-sm text-zinc-600 dark:text-zinc-400">
          {draft.file.replace("uploads/", "")} / {tabsOf(draft)}: {draft.drafts.length} rows, read exactly as written.
        </p>
      )}
    </Card>
  );
}

/** Tabs of a workbook as checkboxes (hidden tabs are never offered). */
function TabPicker({ tabs, chosen, onChange, hint, action }: {
  tabs: string[]; chosen: string[]; onChange: (tabs: string[]) => void; hint: string; action?: ReactNode;
}) {
  return (
    <div className="mt-3 rounded-md border border-zinc-200 p-3 dark:border-zinc-800">
      <div className="mb-2 text-xs text-zinc-500">{hint}</div>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        {tabs.map((t) => (
          <Check key={t} label={t} checked={chosen.includes(t)}
                 onChange={(e) => onChange(e.target.checked ? tabs.filter((x) => x === t || chosen.includes(x)) : chosen.filter((x) => x !== t))} />
        ))}
        {action}
      </div>
    </div>
  );
}

/** The draft's rows as read: group headings, then each row's number, description and sub-categories. */
function DraftRows({ draft }: { draft: Schemas["DraftState"] }) {
  const groups = useMemo(() => {
    const out = new Map<string, Schemas["Draft"][]>();
    for (const d of draft.drafts) out.set(d.group || "–", [...(out.get(d.group || "–") ?? []), d]);
    return [...out.entries()];
  }, [draft]);
  return (
    <div className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="text-left text-zinc-500">
            <th className="w-16 p-2">Row</th><th className="p-2">Category Description</th><th className="w-1/3 p-2">Sub-categories</th>
          </tr>
        </thead>
        <tbody>
          {groups.map(([group, rows]) => [
            <tr key={`g-${group}`}><td colSpan={3} className="bg-zinc-100 p-2 font-semibold dark:bg-zinc-800">{group}</td></tr>,
            ...rows.map((d) => (
              <tr key={d.id} className="border-b border-zinc-100 align-top dark:border-zinc-800">
                <td className="p-2 tabular-nums text-zinc-500">{d.id}</td>
                <td className="p-2">{d.description}</td>
                <td className="p-2 text-zinc-600 dark:text-zinc-400">{d.sub_categories.map((s) => <div key={s}>{s}</div>)}</td>
              </tr>
            )),
          ])}
        </tbody>
      </table>
    </div>
  );
}
