/** The client's draft list, read as written (spec 18 A-C): one tab, or several read as one draft. Shaping it
 * into the list for the client returns with the new brain (spec 22 D). */
import type { Inputs, Schemas } from "@tendersure/api-client";
import { createFileRoute } from "@tanstack/react-router";
import { type ReactNode, useMemo, useState } from "react";
import { BriefBox } from "../components/BriefBox";
import { Badge, Button, Card, Check, ErrorNotice, Field, Select } from "../components/ui";
import { UploadButton } from "../components/UploadButton";
import { useExercise, useRefine, useRefineActions } from "../lib/api";

export const Route = createFileRoute("/exercises/$exerciseId/refine")({ component: DraftPage });

const same = (a: string[], b: string[]) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());

function DraftPage() {
  const { exerciseId } = Route.useParams();
  const state = useRefine(exerciseId);
  if (state.error) return <ErrorNotice error={state.error} />;
  if (!state.data) return null;
  const draft = state.data.draft ?? null;
  return (
    <div className="space-y-6">
      <DraftStep exerciseId={exerciseId} draft={draft} />
      {draft && <DraftRows draft={draft} />}
      <BriefBox exerciseId={exerciseId} />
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
