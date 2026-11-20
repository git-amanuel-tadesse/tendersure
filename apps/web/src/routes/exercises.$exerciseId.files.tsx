/** The exercise's files, and the check of an uploaded workbook (spec 22 C): the platform's rules, the
 * template, the codes. The report lands in checks/; the workbook itself is never changed. */
import { fileUrl } from "@tendersure/api-client";
import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { JobPanel } from "../components/JobPanel";
import { Badge, Button, Card, Check, Empty, ErrorNotice, Notice } from "../components/ui";
import { UploadButton } from "../components/UploadButton";
import { type CheckOut, keys, useCheck, useExercise, useJob } from "../lib/api";

export const Route = createFileRoute("/exercises/$exerciseId/files")({ component: Files });

const size = (n: number) => (n < 1024 ? `${n} B` : n < 1 << 20 ? `${(n / 1024).toFixed(0)} KB` : `${(n / (1 << 20)).toFixed(1)} MB`);

function Files() {
  const { exerciseId } = Route.useParams();
  const ex = useExercise(exerciseId).data;
  const [state, setState] = useState(false);
  const check = useCheck(exerciseId);
  const [checking, setChecking] = useState<{ file: string; job: string } | null>(null);
  const job = useJob(checking?.job, [keys.exercise(exerciseId)]).data;
  const result = job?.status === "done" ? (job.result as CheckOut) : null;
  const files = (ex?.files ?? []).filter((f) => state || !f.path.endsWith(".json"));
  const run = (file: string) =>
    check.mutate({ file }, { onSuccess: (j) => setChecking({ file, job: j.id }) });
  return (
    <div className="space-y-6">
      {checking && (
        <Card title={`Check of ${checking.file.replace("uploads/", "")}`}>
          <JobPanel jobId={checking.job} compact />
          {result && (
            <div className="mt-3 space-y-2">
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <Badge tone={result.errors ? "bad" : "good"}>{result.errors} errors</Badge>
                <Badge tone={result.warnings ? "warn" : "neutral"}>{result.warnings} warnings</Badge>
                <a className="text-accent-700 hover:underline" href={fileUrl(exerciseId, result.report)}>The findings, by sheet and row (.xlsx)</a>
              </div>
              {Object.keys(result.error_rules).length > 0 && (
                <Notice tone="bad" title="Errors by rule">
                  {Object.entries(result.error_rules).sort((a, b) => b[1] - a[1]).map(([rule, n]) => `${rule} ${n}`).join(" · ")}
                </Notice>
              )}
            </div>
          )}
        </Card>
      )}
      <ErrorNotice error={check.error} />
      <Card title="Files of this exercise" actions={<>
        <Check label="Show the app's own state (.json)" checked={state} onChange={(e) => setState(e.target.checked)} />
        <UploadButton exerciseId={exerciseId} label="Upload a file…" />
      </>}>
        {!files.length && <Empty>No file yet. Uploads go to uploads/; checks write their findings to checks/.</Empty>}
        <ul className="divide-y divide-zinc-100 text-sm dark:divide-zinc-800">
          {files.map((f) => (
            <li key={f.path} className="flex items-center justify-between gap-4 py-2">
              <a className="text-accent-700 hover:underline" href={fileUrl(exerciseId, f.path)}>{f.path}</a>
              <span className="flex items-center gap-3">
                {f.path.startsWith("uploads/") && /\.xlsx$/i.test(f.path) && (
                  <Button variant="ghost" busy={check.isPending && checking?.file !== f.path} onClick={() => run(f.path)}>Check</Button>
                )}
                <span className="text-xs text-zinc-500 tabular-nums">{size(f.size)} · {f.modified.replace("T", " ")}</span>
              </span>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
