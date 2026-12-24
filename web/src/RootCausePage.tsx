import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowLeft, CircleHelp, Crosshair, LoaderCircle, OctagonX, type LucideIcon } from "lucide-react";
import { useId, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { getSearch, startSearch, stopSearch, type Candidate, type Run, type Search, type Tally } from "./api";
import { ChangeRow } from "./ComparePage";
import { changesBetween } from "./timeline";
import { Button, Notice } from "./ui";

export function RootCauseButton({ run }: { run: Run }) {
  const navigate = useNavigate();
  const start = useMutation({
    mutationFn: () => startSearch(run.mode === "replay" ? run.parent_run_id! : run.id),
    onSuccess: ({ id }) => navigate(`/searches/${id}`),
  });
  if (run.verdict !== "failed") return null;
  const latest = run.searches[0];
  return (
    <>
      {start.error && <span role="alert" className="max-w-md text-fail">{start.error.message}</span>}
      {latest ? (
        <Link to={`/searches/${latest.id}`} className="whitespace-nowrap text-beam underline underline-offset-4">
          {latest.cause_step ? `Cause: step ${latest.cause_step}` : "Last search"}
        </Link>
      ) : null}
      <Button data-tour="cause" onClick={() => start.mutate()} disabled={start.isPending}>
        <Crosshair aria-hidden size={16} /> Find the cause
      </Button>
    </>
  );
}

export function RootCausePage() {
  const id = useParams().id!;
  const search = useQuery({
    queryKey: ["search", id],
    queryFn: () => getSearch(id),
    refetchInterval: (query) => (query.state.data?.status === "running" ? 1000 : false),
  });
  if (search.error) return <Notice title="This search could not be opened.">{search.error.message}</Notice>;
  if (!search.data) return null;
  return <Report search={search.data} />;
}

const STATES: Record<Search["status"], { label: string; icon: LucideIcon; color: string }> = {
  running: { label: "Searching", icon: LoaderCircle, color: "text-beam" },
  found: { label: "Cause found", icon: Crosshair, color: "text-pass" },
  not_found: { label: "No single cause", icon: CircleHelp, color: "text-drift" },
  stopped: { label: "Stopped", icon: OctagonX, color: "text-drift" },
};

function Report({ search }: { search: Search }) {
  const stop = useMutation({ mutationFn: () => stopSearch(search.id) });
  const { label, icon: Icon, color } = STATES[search.status];
  const cause = search.candidates.find((candidate) => candidate.clear);
  const tried = search.candidates.filter((candidate) => candidate.swapped.runs > 0);
  const waiting = search.candidates.filter((candidate) => candidate.swapped.runs === 0);

  return (
    <div className="min-w-3xl">
      <header className="flex items-center gap-4 border-b border-seam bg-panel px-5 py-3">
        <Link to={`/runs/${search.run_id}`} aria-label="Back to the run" className="rounded p-1 text-dim hover:text-ink">
          <ArrowLeft size={20} />
        </Link>
        <h1 className="font-label text-2xl font-semibold">Why did {search.run_id} fail?</h1>
      </header>
      <main className="mx-auto max-w-4xl px-6 py-8">
        <div className="flex items-start gap-6">
          <div role="status">
            <p className={`flex items-center gap-2 font-label text-2xl font-semibold ${color}`}>
              <Icon aria-hidden size={22} className={search.status === "running" ? "motion-safe:animate-spin" : ""} />
              {label}
            </p>
            <p className="mt-2 text-lg">{search.status === "running" ? progress(search) : search.conclusion}</p>
          </div>
          {search.status === "running" && (
            <Button className="ml-auto" onClick={() => stop.mutate()} disabled={stop.isPending || stop.isSuccess}>
              {stop.isSuccess ? "Stopping" : "Stop"}
            </Button>
          )}
        </div>

        {cause && (
          <section className="mt-8">
            <h2 className="text-lg font-semibold">What step {cause.step} returned</h2>
            <div className="label mt-3 grid grid-cols-2 gap-6">
              <span>In this run</span>
              <span>In the good run</span>
            </div>
            {changesBetween(cause.before, cause.after).map((change) => (
              <ChangeRow key={change.path.join(".")} change={change} />
            ))}
            <Link to={`/runs/${search.run_id}?step=${cause.step}`} className="mt-4 inline-block text-beam underline underline-offset-4">
              Open step {cause.step} to edit and fork it
            </Link>
          </section>
        )}

        {tried.length > 0 && <PassRates tried={tried} />}
        {waiting.length > 0 && search.status === "found" && (
          <p className="mt-5 text-dim">
            Not tried: {waiting.map((candidate) => `step ${candidate.step}`).join(", ")}. The search stops at the
            earliest step with a clear effect, because later steps follow from it.
          </p>
        )}
        <p className="mt-5 text-dim">
          Compared with{" "}
          <Link to={`/runs/${search.good_run_id}`} className="font-mono text-sm text-ink underline underline-offset-4">
            {search.good_run_id}
          </Link>
          , a run that passed with the same request.
        </p>
      </main>
    </div>
  );
}

function progress(search: Search): string {
  const current = search.candidates.findLast((candidate) => candidate.swapped.runs > 0) ?? search.candidates[0]!;
  const confirming = current.confirm_swapped.runs > 0;
  const groups = confirming ? [current.confirm_swapped, current.confirm_kept] : [current.swapped, current.kept];
  const done = groups[0]!.runs + groups[1]!.runs;
  const total = 2 * (confirming ? search.confirm : search.runs);
  return `${confirming ? "Double-checking" : "Trying"} step ${current.step} (${current.name}): ${done} of ${total} runs done.`;
}

/** Two bars per step: pass rate with the good run's result swapped in, and with the step kept. */
function PassRates({ tried }: { tried: Candidate[] }) {
  const id = useId();
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="mt-10" aria-labelledby={id}>
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
        <h2 id={id} className="text-lg font-semibold">Runs that passed</h2>
        <ul className="flex gap-5">
          <Legend color="bg-swapped" text="Good result swapped in" />
          <Legend color="bg-kept" text="Step kept as it was" />
        </ul>
        <button
          type="button"
          onClick={() => setAsTable(!asTable)}
          className="ml-auto text-beam underline underline-offset-4"
        >
          {asTable ? "Show chart" : "Show table"}
        </button>
      </div>
      {asTable ? <RatesTable tried={tried} /> : <RatesChart tried={tried} />}
    </section>
  );
}

function Legend({ color, text }: { color: string; text: string }) {
  return (
    <li className="flex items-center gap-2 text-dim">
      <span aria-hidden className={`size-3 rounded-xs ${color}`} /> {text}
    </li>
  );
}

/** Screening and confirming runs ask the same question, so the bars show them together. */
function together(a: Tally, b: Tally): { passes: number; runs: number } {
  return { passes: a.passes + b.passes, runs: a.runs + b.runs };
}

function RatesChart({ tried }: { tried: Candidate[] }) {
  return (
    <div className="mt-4 grid grid-cols-[minmax(9rem,max-content)_minmax(0,1fr)] gap-x-5">
      {tried.map((candidate) => (
        <div key={candidate.step} className="contents">
          <div className="border-r border-dim py-3 pr-5">
            <div>Step {candidate.step}</div>
            <div className="font-mono text-sm text-dim">{candidate.name}</div>
          </div>
          <div className="-ml-5 flex flex-col justify-center gap-0.5 py-3">
            <Bar color="bg-swapped" title="Good result swapped in" {...together(candidate.swapped, candidate.confirm_swapped)} />
            <Bar color="bg-kept" title="Step kept as it was" {...together(candidate.kept, candidate.confirm_kept)} />
          </div>
        </div>
      ))}
    </div>
  );
}

function Bar({ color, title, passes, runs }: { color: string; title: string; passes: number; runs: number }) {
  const share = runs ? passes / runs : 0;
  return (
    <div className="group relative flex h-5 items-center gap-2" tabIndex={0} aria-label={`${title}: ${passes} of ${runs} passed`}>
      <div className={`h-full rounded-r ${color}`} style={{ width: `calc((100% - 6rem) * ${share})` }} />
      <span className="text-sm whitespace-nowrap tabular-nums">{runs ? `${passes} of ${runs}` : "waiting"}</span>
      <span className="pointer-events-none absolute bottom-full left-5 z-10 mb-1 hidden rounded border border-seam bg-raised px-2.5 py-1 text-sm whitespace-nowrap group-hover:block group-focus:block">
        {title}: {Math.round(share * 100)}% of {runs} runs passed
      </span>
    </div>
  );
}

function RatesTable({ tried }: { tried: Candidate[] }) {
  const cell = ({ passes, runs, likely_range: [low, high] }: Tally) =>
    runs ? `${passes} of ${runs} (${Math.round(low * 100)}–${Math.round(high * 100)}%)` : "–";
  return (
    <>
      <table className="mt-4 w-full text-left tabular-nums">
        <thead>
          <tr className="label *:py-1 *:pr-5 *:font-semibold">
            <th>Step</th><th>Swapped</th><th>Kept</th><th>Swapped, double-check</th><th>Kept, double-check</th>
          </tr>
        </thead>
        <tbody>
          {tried.map((candidate) => (
            <tr key={candidate.step} className="border-t border-seam *:py-2 *:pr-5">
              <td>{candidate.step} <span className="font-mono text-sm text-dim">{candidate.name}</span></td>
              <td>{cell(candidate.swapped)}</td>
              <td>{cell(candidate.kept)}</td>
              <td>{cell(candidate.confirm_swapped)}</td>
              <td>{cell(candidate.confirm_kept)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-sm text-dim">In brackets: where the true pass rate probably lies.</p>
    </>
  );
}
