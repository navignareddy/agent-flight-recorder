export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };

export type RunSummary = {
  id: string;
  agent_name: string;
  mode: "record" | "replay";
  status: "running" | "completed" | "error" | "diverged";
  verdict: "passed" | "failed" | null;
  parent_run_id: string | null;
  input: Json;
  created_at: string;
  duration_ms: number | null;
  step_count: number;
};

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
  original: {
    code_version: string;
    duration_ms: number | null;
    output: Json;
    error: RecordedError | null;
  };
  steps: Step[];
};

async function request<T>(path: string, method = "GET"): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`api${path}`, { method });
  } catch {
    throw new Error("The server is not answering. Check that `afr serve` is still running in Terminal.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.detail ?? `The server reported an error (${response.status}).`);
  }
  return response.json();
}

export const listRuns = () => request<RunSummary[]>("/runs");
export const getRun = (id: string) => request<Run>(`/runs/${encodeURIComponent(id)}`);
export const replayRun = (id: string) =>
  request<Run>(`/runs/${encodeURIComponent(id)}/replay`, "POST");
export const loadSample = () => request<{ id: string }>("/sample", "POST");
