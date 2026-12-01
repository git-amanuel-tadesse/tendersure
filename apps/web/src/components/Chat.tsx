/** The conversation with the agent, shared by both steps of a job (the category list, the criteria): the
 * messages (the agent's live steps while it works; its changes with their reasons; what came from the web),
 * the places the next message points at, and the composer. */
import type { Schemas } from "@tendersure/api-client";
import { type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";
import type { Job } from "../lib/api";
import { Badge, Button, ErrorNotice, Input, Notice, Spinner, Textarea } from "./ui";

type Message = Schemas["MessageOut"];
type Change = Schemas["ChangeOut"];

/** A place the next message points at: `label` on its chip, `ref` in the message ("sheet 12, question …"). */
export type Pin = { key: string; label: string; ref: string };

const AUTHOR = "tendersure.author";
export const readAuthor = () => { try { return localStorage.getItem(AUTHOR) ?? ""; } catch { return ""; } };
export const keepAuthor = (v: string) => { try { localStorage.setItem(AUTHOR, v); } catch { /* private window */ } };

export function Chat({ header, messages, running, pins, setPins, onSend, sendBusy, sendError, placeholder, unit, onPick }: {
  header: ReactNode;
  messages: Message[];
  running?: Job | null;                     // the message job, while it runs (its lines are the agent's steps)
  pins: Pin[];
  setPins: (p: Pin[]) => void;
  onSend: (text: string, author: string, done: () => void) => void;
  sendBusy: boolean;
  sendError: unknown;
  placeholder: string;
  unit: "sheets" | "categories";
  onPick?: (where: string) => void;         // a sheet or category named in a change
}) {
  const [text, setText] = useState("");
  const [author, setAuthor] = useState(readAuthor);
  const end = useRef<HTMLDivElement>(null);
  const busy = sendBusy || (!!running && !["done", "failed", "interrupted"].includes(running.status));
  // A block, not an expression: newer browsers return a promise from scrollIntoView, and an effect must
  // return nothing or a cleanup function (React calls whatever it gets back when the page closes).
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages.length, running?.lines.length]);
  const submit = () => {
    if (!text.trim() || busy) return;
    const body = (pins.length ? `About ${pins.map((p) => p.ref).join("; ")}:\n` : "") + text.trim();
    keepAuthor(author);
    onSend(body, author, () => { setText(""); setPins([]); });
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit(); }
  };
  return (
    <div className="flex min-h-[70vh] flex-col rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      {header}
      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3" style={{ maxHeight: "60vh" }}>
        {messages.map((m) => <MessageView key={m.id} m={m} unit={unit} onPick={onPick} />)}
        {busy && running && (
          <div className="rounded-lg bg-zinc-50 p-3 text-sm dark:bg-zinc-800/60">
            <div className="mb-1 flex items-center gap-2 text-zinc-500"><Spinner /> Working on it…</div>
            {running.lines.length > 0 && (
              <ul className="space-y-0.5 font-mono text-xs text-zinc-500">
                {running.lines.slice(-8).map((l, i) => <li key={i} className="truncate">{l}</li>)}
              </ul>
            )}
          </div>
        )}
        {running?.status === "failed" && <Notice tone="bad">{running.error}</Notice>}
        <div ref={end} />
      </div>
      <div className="space-y-2 border-t border-zinc-200 p-3 dark:border-zinc-800">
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
        <Textarea rows={3} className="w-full" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey}
                  placeholder={placeholder} />
        <ErrorNotice error={sendError} />
        <div className="flex items-center justify-between gap-2">
          <Input className="w-40" placeholder="Your name" value={author} onChange={(e) => setAuthor(e.target.value)} />
          <Button disabled={!text.trim() || busy} busy={busy} onClick={submit}>Send</Button>
        </div>
      </div>
    </div>
  );
}

function MessageView({ m, unit, onPick }: { m: Message; unit: "sheets" | "categories"; onPick?: (where: string) => void }) {
  const [open, setOpen] = useState(false);
  const [steps, setSteps] = useState(false);
  if (m.role === "system") {
    return m.error ? <Notice tone="bad">{m.text}</Notice> : <p className="text-center text-xs text-zinc-500">{m.text}</p>;
  }
  if (m.role === "team") {
    return (
      <div className="ml-10 rounded-lg bg-accent-50 px-3 py-2 text-sm dark:bg-accent-800/30">
        <div className="mb-0.5 text-xs text-zinc-500">{m.author || "team"} · {m.at.slice(5, 16)}</div>
        <div className="whitespace-pre-wrap">{m.text}</div>
      </div>
    );
  }
  const by = groupChanges(m.changes);
  const places = Object.keys(by).filter(Boolean);
  const name = (where: string) => (unit === "categories" ? `category ${where}` : where);
  return (
    <div className="mr-10 rounded-lg bg-zinc-50 px-3 py-2 text-sm dark:bg-zinc-800/60">
      <div className="mb-0.5 text-xs text-zinc-500">agent · version {m.version}</div>
      <div className="whitespace-pre-wrap">{rich(m.text)}</div>
      <div className="mt-2 flex flex-wrap gap-3 text-xs">
        {m.changes.length > 0 && (
          <button className="text-accent-700 hover:underline" onClick={() => setOpen(!open)}>
            {open ? "Hide" : "Show"} {m.changes.length} changes{places.length ? ` in ${places.length} ${unit}` : ""}
          </button>
        )}
        {m.steps.length > 0 && (
          <button className="text-zinc-500 hover:underline" onClick={() => setSteps(!steps)}>
            {steps ? "Hide" : "What it looked at"} ({m.steps.length} steps)
          </button>
        )}
      </div>
      {m.notes.length > 0 && <div className="mt-1 text-xs text-zinc-500">{m.notes.join(" · ")}</div>}
      {m.steps.filter((x) => x.tool === "web").map((x, i) => (
        <div key={i} className="mt-2 rounded border border-sky-200 bg-sky-50 px-2 py-1 text-xs dark:border-sky-900 dark:bg-sky-950/40">
          <div className="font-medium text-sky-800 dark:text-sky-200">From the web</div>
          <div className="whitespace-pre-wrap text-zinc-700 dark:text-zinc-300">{x.result}</div>
        </div>
      ))}
      {open && (
        <div className="mt-2 max-h-72 space-y-2 overflow-y-auto">
          {Object.entries(by).map(([where, cs]) => (
            <div key={where || "-"}>
              {where && (onPick
                ? <button className="text-xs font-medium text-accent-700 hover:underline" onClick={() => onPick(where)}>{name(where)}</button>
                : <span className="text-xs font-medium">{name(where)}</span>)}
              <ul className="mt-0.5 space-y-0.5 text-xs">
                {cs.map((c, i) => (
                  <li key={i}>
                    <Badge tone={c.what === "removed" ? "bad" : c.what === "added" ? "good" : "neutral"}>{c.what}</Badge>{" "}
                    {c.question && <span>{c.question}</span>}
                    {c.detail && <span className="text-zinc-500">{c.question ? " → " : ""}{c.detail}</span>}
                    {c.why && <div className="text-zinc-500 italic">{c.why}</div>}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
      {steps && (
        <ol className="mt-2 max-h-60 space-y-1 overflow-y-auto font-mono text-xs text-zinc-500">
          {m.steps.map((s, i) => <Step key={i} tool={s.tool} args={s.args} result={s.result} />)}
        </ol>
      )}
    </div>
  );
}

/** One step the agent took: the tool, its arguments, and its whole result when opened. */
export function Step({ tool, args, result }: { tool: string; args: string; result: string }) {
  const lines = result.split("\n");
  return (
    <li>
      <details>
        <summary className="cursor-pointer">
          <span className="text-zinc-700 dark:text-zinc-300">{tool}</span> {args} → {lines[0]}
          {lines.length > 1 && <span className="text-zinc-400"> (+{lines.length - 1} lines)</span>}
        </summary>
        <pre className="mt-1 max-h-60 overflow-auto rounded bg-zinc-100 p-2 whitespace-pre-wrap dark:bg-zinc-900">{result}</pre>
      </details>
    </li>
  );
}

/** The reply's own emphasis: **bold** and `code`, as models write them; everything else as plain text. */
export function rich(text: string): ReactNode[] {
  return text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4 ? <strong key={i}>{part.slice(2, -2)}</strong>
      : part.startsWith("`") && part.endsWith("`") && part.length > 2
        ? <code key={i} className="rounded bg-zinc-200 px-1 text-xs dark:bg-zinc-700">{part.slice(1, -1)}</code>
        : part);
}

function groupChanges(cs: Change[]) {
  const out: Record<string, Change[]> = {};
  for (const c of cs) (out[c.sheet] ??= []).push(c);
  return out;
}
