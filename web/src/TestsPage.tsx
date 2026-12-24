import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CircleDashed, CircleHelp, OctagonX, Split, X, type LucideIcon } from "lucide-react";
import { Link } from "react-router";

import { checkTest, listTests, updateRecording, type SavedTest, type TestOutcome, type TestResult } from "./api";
import { Button, formatTime, PageHeader } from "./ui";

const OUTCOMES: Record<TestOutcome, { label: string; icon: LucideIcon; color: string }> = {
  running: { label: "Running", icon: CircleDashed, color: "text-beam" },
  passed: { label: "Passed", icon: Check, color: "text-pass" },
  failed: { label: "Failed", icon: X, color: "text-fail" },
  diverged: { label: "Needs re-recording", icon: Split, color: "text-drift" },
  unproven: { label: "Not proven yet", icon: CircleHelp, color: "text-drift" },
  error: { label: "Could not run", icon: OctagonX, color: "text-fail" },
};

const percent = (rate: number) => `${Math.round(rate * 100)}%`;

export function TestsPage() {
  const tests = useQuery({
    queryKey: ["tests"],
    queryFn: listTests,
    refetchInterval: (query) =>
      query.state.data?.some((test) => test.results.some((result) => result.outcome === "running")) ? 1000 : 5000,
  });
  return (
    <main className="mx-auto max-w-6xl px-6 py-8">
      <PageHeader />
      {tests.error && (
        <p role="alert" className="mt-6 rounded border border-fail/50 px-4 py-3 text-fail">{tests.error.message}</p>
      )}
      {tests.data?.length === 0 && (
        <section className="mt-16 max-w-2xl">
          <h2 className="text-2xl font-semibold">Make sure a bug stays fixed</h2>
          <p className="mt-3 text-lg text-dim">
            Open a run and click <strong className="font-medium text-ink">Save as test</strong>. The test is a
            file in your project, so GitHub can check it each time the code changes.
          </p>
        </section>
      )}
      <div className="mt-8 space-y-6">
        {tests.data?.map((test) => <TestCard key={test.name} test={test} />)}
      </div>
    </main>
  );
}

function TestCard({ test }: { test: SavedTest }) {
  const queries = useQueryClient();
  const refresh = () => queries.invalidateQueries({ queryKey: ["tests"] });
  const check = useMutation({ mutationFn: (live: boolean) => checkTest(test.name, live), onSettled: refresh });
  const keep = useMutation({ mutationFn: (runId: string) => updateRecording(test.name, runId), onSettled: refresh });

  const quick = test.results.find((result) => !result.live);
  const live = test.results.find((result) => result.live);
  const running = live?.outcome === "running";
  const stale = !test.recording_passes || quick?.outcome === "diverged";
  const error = check.error ?? keep.error;

  return (
    <section aria-label={test.name} className="rounded border border-seam bg-panel p-5">
      <header className="flex flex-wrap items-center gap-3">
        <h2 className="text-xl font-semibold">{test.name}</h2>
        <span className="text-dim">
          {test.agent_name}
          {test.step !== null && `, forked from step ${test.step}`}
        </span>
        <div className="ml-auto flex gap-3">
          <Button onClick={() => check.mutate(false)} disabled={check.isPending}>Quick check</Button>
          <Button onClick={() => check.mutate(true)} disabled={check.isPending || running}>Live check</Button>
        </div>
      </header>
      {error && <p role="alert" className="mt-3 text-fail">{error.message}</p>}

      <div className="mt-5 grid gap-6 md:grid-cols-2">
        <Latest title="Quick check" about="Replays the recording. Needs no model." result={quick} />
        <Latest
          title="Live check"
          about={`Runs the agent ${test.runs} times. ${percent(test.required_pass_rate)} must pass.`}
          result={live}
        />
      </div>

      {stale && live?.outcome === "passed" && live.passing_run_id && (
        <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-seam pt-4">
          <p className="text-dim">The live check passed, but the recording is out of date.</p>
          <Button onClick={() => keep.mutate(live.passing_run_id!)} disabled={keep.isPending}>
            Keep a passing run as the recording
          </Button>
        </div>
      )}
      {test.results.length > 0 && <History results={test.results} />}
    </section>
  );
}

function Outcome({ outcome }: { outcome: TestOutcome }) {
  const { label, icon: Icon, color } = OUTCOMES[outcome];
  return (
    <span className={`inline-flex items-center gap-1.5 font-label text-lg font-semibold ${color}`}>
      <Icon aria-hidden size={17} strokeWidth={2.5} /> {label}
    </span>
  );
}

function Latest({ title, about, result }: { title: string; about: string; result?: TestResult }) {
  return (
    <div role="group" aria-label={title}>
      <h3 className="font-medium">{title}</h3>
      <p className="text-dim">{about}</p>
      <div className="mt-2">
        {!result ? (
          <span className="text-dim">Not run yet</span>
        ) : (
          <>
            <Outcome outcome={result.outcome} />
            {result.outcome === "running" && (
              <p className="tabular-nums">{result.finished_runs} of {result.runs} runs done, {result.passes} passed</p>
            )}
            {result.live && ["passed", "failed"].includes(result.outcome) && <PassRate result={result} />}
            {result.message && <p className="mt-1">{result.message}</p>}
          </>
        )}
      </div>
    </div>
  );
}

function PassRate({ result }: { result: TestResult }) {
  const [low, high] = result.likely_range;
  return (
    <>
      <p className="tabular-nums">{result.passes} of {result.runs} runs passed</p>
      <p className="text-dim tabular-nums">
        The true pass rate is probably between {percent(low)} and {percent(high)}.
      </p>
    </>
  );
}

function History({ results }: { results: TestResult[] }) {
  return (
    <details className="mt-5 border-t border-seam pt-4">
      <summary className="cursor-pointer text-dim hover:text-ink">History ({results.length})</summary>
      <table className="mt-3 w-full text-left">
        <thead>
          <tr className="label *:py-1 *:pr-6 *:font-semibold">
            <th>Outcome</th><th>Check</th><th>Passed</th><th>Commit</th><th>When</th><th>Runs</th>
          </tr>
        </thead>
        <tbody>
          {results.map((result) => (
            <tr key={result.id} className="border-t border-seam/60 *:py-2 *:pr-6 *:align-top">
              <td className="whitespace-nowrap"><Outcome outcome={result.outcome} /></td>
              <td>{result.live ? "Live" : "Quick"}</td>
              <td className="whitespace-nowrap tabular-nums">{result.live ? `${result.passes} of ${result.outcome === "running" ? result.finished_runs : result.runs}` : "–"}</td>
              <td className="font-mono text-sm" title={result.commit_sha?.endsWith("+") ? "With uncommitted changes" : undefined}>
                {result.commit_sha ?? "–"}
              </td>
              <td className="whitespace-nowrap">{formatTime(result.created_at)}</td>
              <td className="flex flex-wrap gap-x-2">
                {result.run_ids.map((id, index) => (
                  <Link key={id} to={`/runs/${id}`} aria-label={`Open run ${index + 1}`} className="text-beam underline underline-offset-4">
                    {index + 1}
                  </Link>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}
