/**
 * The app's data: one TanStack Query hook per API call, through the generated client only.
 *
 * Long steps are jobs. Starting one returns the job; useJob polls it until it
 * has finished and then refreshes what the job changed. A page reloaded while
 * a job runs finds it again with useLatestJob.
 */
import { api, formData, type Inputs, type Schemas, unwrap } from "@tendersure/api-client";
import { type QueryKey, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

export type Job = Schemas["Job"];
export type Exercise = Schemas["ExerciseDetail"];
/** A check job's result (tendersure_api.check_api.CheckOut): job results are not in the contract. */
export type CheckOut = { errors: number; warnings: number; report: string; error_rules: Record<string, number> };

export const keys = {
  settings: ["settings"] as const,
  bank: ["bank"] as const,
  bankContents: ["bank", "contents"] as const,
  bankList: (id: number) => ["bank", "list", id] as const,
  exercises: ["exercises"] as const,
  exercise: (id: string) => ["exercise", id] as const,
  brief: (id: string) => ["brief", id] as const,
  refine: (id: string) => ["refine", id] as const,
  agent: (id: string) => ["agent", id] as const,
  list: (id: string) => ["list", id] as const,
  listVersion: (id: string, v: number) => ["list", id, "version", v] as const,
  agentSheet: (id: string, code: string) => ["agent", id, "sheet", code] as const,
  job: (id: string) => ["job", id] as const,
  jobs: (exerciseId: string | undefined, kind?: string) => ["jobs", exerciseId ?? "", kind ?? ""] as const,
};

const path = (exercise_id: string) => ({ params: { path: { exercise_id } } });
const multipart = { bodySerializer: (b: unknown) => b as FormData };

// --- settings, bank, exercises ------------------------------------------------------------

export const useSettings = () =>
  useQuery({ queryKey: keys.settings, queryFn: () => unwrap(api.GET("/api/settings")) });

export const useBank = () => useQuery({ queryKey: keys.bank, queryFn: () => unwrap(api.GET("/api/bank")) });

export const useExercises = () =>
  useQuery({ queryKey: keys.exercises, queryFn: () => unwrap(api.GET("/api/exercises")) });

export const useExercise = (id: string) =>
  useQuery({ queryKey: keys.exercise(id), queryFn: () => unwrap(api.GET("/api/exercises/{exercise_id}", path(id))) });

/** The client's brief: one per exercise, read first by every model step (spec 07 B). */
export const useBrief = (id: string) =>
  useQuery({ queryKey: keys.brief(id), queryFn: () => unwrap(api.GET("/api/exercises/{exercise_id}/brief", path(id))) });

export function useSetBrief(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (text: string) => unwrap(api.PUT("/api/exercises/{exercise_id}/brief", { ...path(id), body: { text } })),
    onSuccess: (b) => qc.setQueryData(keys.brief(id), b),
  });
}

export function useCreateExercise() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Inputs["NewExercise"]) => unwrap(api.POST("/api/exercises", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.exercises }),
  });
}

export function useUpload(exerciseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) =>
      unwrap(api.POST("/api/exercises/{exercise_id}/files", {
        ...path(exerciseId), body: formData({ file }) as never, ...multipart,
      })),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.exercise(exerciseId) }),
  });
}

export type Standing = "approved" | "generated" | "past";
export type ListStanding = Standing | "draft";
/** Where work comes from (spec 22 A2): its standing, round, date and a note. */
export type SourceFields = { standing: Standing; round: string; date: string; note: string };

/** Workbooks for the bank, with their source; each file's name carries its path inside a picked folder. */
export const useIngest = () =>
  useMutation({
    mutationFn: ({ files, ...source }: { files: File[] } & SourceFields) =>
      unwrap(api.POST("/api/bank/ingest", {
        body: formData({ files, ...source }, { files: files.map((f) => f.webkitRelativePath || f.name) }) as never,
        ...multipart,
      })),
  });

/** What the bank holds, by client: records, workbooks (source, sheets with grades) and category lists. */
export const useBankContents = () =>
  useQuery({ queryKey: keys.bankContents, queryFn: () => unwrap(api.GET("/api/bank/contents")) });

/** The bank's records: sources, clients and category lists. Each answer is the bank's new contents. */
export function useBankActions() {
  const qc = useQueryClient();
  const settled = (data?: Schemas["BankContents"]) => {
    if (data) qc.setQueryData(keys.bankContents, data);
    qc.invalidateQueries({ queryKey: keys.bank });
  };
  return {
    setSource: useMutation({
      mutationFn: ({ hash, ...body }: { hash: string } & Inputs["SourceIn"]) =>
        unwrap(api.PATCH("/api/bank/workbooks/{file_hash}", { params: { path: { file_hash: hash } }, body })),
      onSuccess: settled,
    }),
    setClient: useMutation({
      mutationFn: ({ code, ...body }: { code: string } & Inputs["ClientIn"]) =>
        unwrap(api.PUT("/api/bank/clients/{code}", { params: { path: { code } }, body })),
      onSuccess: () => settled(),
    }),
    listTabs: useMutation({
      mutationFn: (file: File) =>
        unwrap(api.POST("/api/bank/lists/tabs", { body: formData({ file }) as never, ...multipart })),
    }),
    addList: useMutation({
      mutationFn: ({ file, tabs, ...fields }: { file: File; tabs: string[]; client: string; standing: ListStanding;
                                                round: string; date: string; note: string }) =>
        unwrap(api.POST("/api/bank/lists", { body: formData({ file, tabs, ...fields }) as never, ...multipart })),
      onSuccess: () => settled(),
    }),
    setListSource: useMutation({
      mutationFn: ({ id, ...body }: { id: number } & Inputs["ListSourceIn"]) =>
        unwrap(api.PATCH("/api/bank/lists/{list_id}", { params: { path: { list_id: id } }, body })),
      onSuccess: settled,
    }),
    removeList: useMutation({
      mutationFn: (id: number) => unwrap(api.DELETE("/api/bank/lists/{list_id}", { params: { path: { list_id: id } } })),
      onSuccess: settled,
    }),
  };
}

export const useListItems = (id: number | null) =>
  useQuery({
    queryKey: keys.bankList(id ?? 0), enabled: id !== null,
    queryFn: () => unwrap(api.GET("/api/bank/lists/{list_id}", { params: { path: { list_id: id! } } })),
  });

// --- jobs ---------------------------------------------------------------------------------

export const FINISHED = ["done", "failed", "interrupted"];
export const isRunning = (job?: Pick<Job, "status"> | null) => !!job && !FINISHED.includes(job.status);

/** A job, polled while it runs; `refresh` is invalidated once when it has finished. */
export function useJob(jobId: string | undefined, refresh: QueryKey[] = []) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: keys.job(jobId ?? ""),
    queryFn: () => unwrap(api.GET("/api/jobs/{job_id}", { params: { path: { job_id: jobId! } } })),
    enabled: !!jobId,
    refetchInterval: (query) => (isRunning(query.state.data) ? 700 : false),
  });
  const seen = useRef<string | null>(null);
  const status = q.data?.status;
  useEffect(() => {
    if (!jobId || !status || !FINISHED.includes(status) || seen.current === jobId) return;
    seen.current = jobId;
    for (const key of refresh) qc.invalidateQueries({ queryKey: key });
    qc.invalidateQueries({ queryKey: ["jobs"] });
  }, [jobId, status, qc]); // not `refresh`: a new array every render, read when the job finishes
  return q;
}

/** The newest job of a kind for an exercise: found again after a reload. */
export function useLatestJob(exerciseId: string | undefined, kind: string) {
  return useQuery({
    queryKey: keys.jobs(exerciseId, kind),
    queryFn: async () => {
      const r = await unwrap(api.GET("/api/jobs", { params: { query: { exercise_id: exerciseId, limit: 20 } } }));
      return r.jobs.find((j) => j.kind === kind) ?? null;
    },
  });
}

// --- refinement ----------------------------------------------------------------------------

export const useRefine = (id: string) =>
  useQuery({ queryKey: keys.refine(id), queryFn: () => unwrap(api.GET("/api/exercises/{exercise_id}/refine", path(id))) });

export function useRefineActions(id: string) {
  const qc = useQueryClient();
  return {
    /** Read the client's draft, as written. */
    chooseDraft: useMutation({
      mutationFn: (body: Inputs["ChooseDraft"]) =>
        unwrap(api.POST("/api/exercises/{exercise_id}/refine/draft", { ...path(id), body })),
      onSuccess: (data) => qc.setQueryData(keys.refine(id), data),
    }),
  };
}

// --- check -----------------------------------------------------------------------------------

/** Check an uploaded workbook, as a job; its result is a CheckOut and its report lands in the files. */
export function useCheck(id: string) {
  return useMutation({
    mutationFn: (body: Inputs["CheckIn"]) => unwrap(api.POST("/api/exercises/{exercise_id}/check", { ...path(id), body })),
  });
}

// --- the agent: the job's conversation (spec 22 D) ---------------------------------------------------------

export type AgentState = Schemas["AgentState"];
export type AgentMessage = Schemas["MessageOut"];
/** A message job's result (tendersure.flows.agent_message): job results are not in the contract. */
export type AgentReply = { reply: string; version: number; changes: number; sheets: number; steps: number };
/** An export job's result. */
export type AgentExport = { workbook: string; version: number; errors: number; warnings: number };

export const useAgent = (id: string) =>
  useQuery({ queryKey: keys.agent(id), queryFn: () => unwrap(api.GET("/api/exercises/{exercise_id}/agent", path(id))) });

export const useAgentSheet = (id: string, code: string | null) =>
  useQuery({
    queryKey: keys.agentSheet(id, code ?? ""), enabled: !!code,
    queryFn: () => unwrap(api.GET("/api/exercises/{exercise_id}/agent/sheets/{code}",
                                  { params: { path: { exercise_id: id, code: code! } } })),
  });

export function useAgentActions(id: string) {
  const qc = useQueryClient();
  return {
    start: useMutation({
      mutationFn: (body: Inputs["StartIn"]) => unwrap(api.POST("/api/exercises/{exercise_id}/agent/start", { ...path(id), body })),
    }),
    draftTabs: useMutation({
      mutationFn: (body: Inputs["DraftTabsIn"]) =>
        unwrap(api.POST("/api/exercises/{exercise_id}/agent/draft-tabs", { ...path(id), body })),
    }),
    send: useMutation({
      mutationFn: (body: Inputs["MessageIn"]) => unwrap(api.POST("/api/exercises/{exercise_id}/agent/message", { ...path(id), body })),
    }),
    undo: useMutation({
      mutationFn: () => unwrap(api.POST("/api/exercises/{exercise_id}/agent/undo", path(id))),
      onSuccess: (data) => {
        qc.setQueryData(keys.agent(id), data);
        qc.invalidateQueries({ queryKey: ["agent", id, "sheet"] });
      },
    }),
    exportBook: useMutation({
      mutationFn: () => unwrap(api.POST("/api/exercises/{exercise_id}/agent/export", path(id))),
    }),
  };
}

// --- step 1: the category list, as a conversation -----------------------------------------------------------

export type ListState = Schemas["ListState"];

export const useList = (id: string) =>
  useQuery({ queryKey: keys.list(id), queryFn: () => unwrap(api.GET("/api/exercises/{exercise_id}/list", path(id))) });

export const useListVersion = (id: string, version: number | null) =>
  useQuery({
    queryKey: keys.listVersion(id, version ?? 0), enabled: !!version,
    queryFn: () => unwrap(api.GET("/api/exercises/{exercise_id}/list/versions/{version}",
                                  { params: { path: { exercise_id: id, version: version! } } })),
  });

export function useListActions(id: string) {
  const qc = useQueryClient();
  return {
    start: useMutation({
      mutationFn: (body: Inputs["ListStartIn"]) => unwrap(api.POST("/api/exercises/{exercise_id}/list/start", { ...path(id), body })),
    }),
    send: useMutation({
      mutationFn: (body: Inputs["ListMessageIn"]) => unwrap(api.POST("/api/exercises/{exercise_id}/list/message", { ...path(id), body })),
    }),
    undo: useMutation({
      mutationFn: () => unwrap(api.POST("/api/exercises/{exercise_id}/list/undo", path(id))),
      onSuccess: (data) => qc.setQueryData(keys.list(id), data),
    }),
    approve: useMutation({
      mutationFn: (body: Inputs["ApproveIn"]) => unwrap(api.POST("/api/exercises/{exercise_id}/list/approve", { ...path(id), body })),
      onSuccess: () => {
        qc.invalidateQueries({ queryKey: keys.list(id) });
        qc.invalidateQueries({ queryKey: keys.bankContents });
        qc.invalidateQueries({ queryKey: keys.exercise(id) });
      },
    }),
  };
}
