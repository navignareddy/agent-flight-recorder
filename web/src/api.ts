export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };

export type RunSummary = {
  id: string;
  agent_name: string;
  mode: "record" | "replay" | "fork" | "test" | "search";
  status: "running" | "completed" | "error" | "diverged";
  verdict: "passed" | "failed" | null;
  parent_run_id: string | null;
  input: Json;
  created_at: string;
  duration_ms: number | null;
  step_count: number;
  fork: { step: number; edit: Edit | null; seed: number } | null;
};

/** A change to what a step returned, or to what it was asked. */
export type Edit = { field: "output" | "input"; value: Json };

export type RecordedError = { type: string; message: string };

export type Step = {
  index: number;
  kind: "llm" | "tool" | "time" | "random";
  name: string;
  effect: "read" | "write" | null;
  input: Json;
  output: Json;
  error: RecordedError | null;
  latency_ms: number;
  input_tokens: number | null;
  output_tokens: number | null;
  source: "recorded" | "edited" | "live" | "simulated";
};

export type Check = { type: string; tool?: string; path?: string; pattern?: string };

export type Divergence = { step: number; reason: string; expected: Json; actual: Json };

export type Run = RunSummary & {
  code_version: string;
  config: { [key: string]: Json };
  checks: Check[];
  failed_checks: Check[] | null;
  output: Json;
  error: RecordedError | null;
  divergence: Divergence | null;
  /** Forks made from this run, or from the original if this is a replay. */
  forks: RunSummary[];
  searches: { id: string; status: Search["status"]; cause_step: number | null }[];
  original: {
    code_version: string;
    duration_ms: number | null;
    output: Json;
    error: RecordedError | null;
  };
  steps: Step[];
};

/** The online demo is built with `vite build --mode demo` and has no server. */
export const IS_DEMO = import.meta.env.MODE === "demo";

async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  if (IS_DEMO) return (await import("./demo")).answerFromRecording<T>(path, method);
  let response: Response;
  try {
    response = await fetch(`api${path}`, {
      method,
      ...(body !== undefined && {
        body: JSON.stringify(body),
        headers: { "Content-Type": "application/json" },
      }),
    });
  } catch {
    throw new Error("The server is not answering. Check that `afr serve` is still running in Terminal.");
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    const detail = typeof problem?.detail === "string" ? problem.detail : null;
    throw new Error(detail ?? `The server reported an error (${response.status}).`);
  }
  return response.json();
}

export const listRuns = () => request<RunSummary[]>("/runs");
export const getRun = (id: string) => request<Run>(`/runs/${encodeURIComponent(id)}`);
export const replayRun = (id: string) =>
  request<Run>(`/runs/${encodeURIComponent(id)}/replay`, "POST");
export const forkRun = (id: string, step: number, edit: Edit | null) =>
  request<{ id: string }>(`/runs/${encodeURIComponent(id)}/fork`, "POST", { step, edit });

export type TestOutcome = "running" | "passed" | "failed" | "diverged" | "unproven" | "error";

export type TestResult = {
  id: string;
  live: boolean;
  outcome: TestOutcome;
  message: string | null;
  passes: number;
  finished_runs: number;
  runs: number;
  required_pass_rate: number;
  likely_range: [number, number];
  run_ids: string[];
  passing_run_id: string | null;
  commit_sha: string | null;
  created_at: string;
};

export type SavedTest = {
  name: string;
  agent_name: string;
  runs: number;
  required_pass_rate: number;
  recording_passes: boolean;
  step: number | null;
  results: TestResult[];
};

export const listTests = () => request<SavedTest[]>("/tests");
export const saveTest = (runId: string, name: string, runs: number, required_pass_rate: number) =>
  request<SavedTest>(`/runs/${encodeURIComponent(runId)}/tests`, "POST", { name, runs, required_pass_rate });
export const checkTest = (name: string, live: boolean) =>
  request<TestResult>(`/tests/${encodeURIComponent(name)}/check`, "POST", { live });
export const updateRecording = (name: string, runId: string) =>
  request<SavedTest>(`/tests/${encodeURIComponent(name)}/recording/${encodeURIComponent(runId)}`, "POST");

export type Tally = { passes: number; runs: number; run_ids: string[]; likely_range: [number, number] };

export type Candidate = {
  step: number;
  name: string;
  kind: Step["kind"];
  before: Json;
  after: Json;
  swapped: Tally;
  kept: Tally;
  confirm_swapped: Tally;
  confirm_kept: Tally;
  clear: boolean;
};

export type Search = {
  id: string;
  run_id: string;
  good_run_id: string;
  status: "running" | "found" | "not_found" | "stopped";
  cause_step: number | null;
  conclusion: string;
  runs: number;
  confirm: number;
  candidates: Candidate[];
};

export const startSearch = (runId: string) =>
  request<Search>(`/runs/${encodeURIComponent(runId)}/root-cause`, "POST", {});
export const getSearch = (id: string) => request<Search>(`/searches/${encodeURIComponent(id)}`);
export const stopSearch = (id: string) => request<null>(`/searches/${encodeURIComponent(id)}/stop`, "POST");

export const loadSample = () => request<{ id: string }>("/sample", "POST");
