import { useQuery } from "@tanstack/react-query";
import { Crosshair, FlaskConical, GitBranch, Repeat, Search } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { IS_DEMO, listRuns, type RunSummary } from "./api";
import { TourButton } from "./Tour";
import { formatDuration, formatTime, outcomeOf, OutcomeBadge, PageHeader, requestText, SampleButton } from "./ui";

const FILTERS = {
  All: () => true,
  Failed: (run: RunSummary) => ["failed", "crashed"].includes(outcomeOf(run)),
  Passed: (run: RunSummary) => outcomeOf(run) === "passed",
  Diverged: (run: RunSummary) => outcomeOf(run) === "diverged",
};
type Filter = keyof typeof FILTERS;

const RECORD_COMMAND = "uv run afr record --until-failed 10";

export function RunsPage() {
  const [filter, setFilter] = useState<Filter>("All");
  const [search, setSearch] = useState("");
  const [showReplays, setShowReplays] = useState(true);
  const [showAutomatic, setShowAutomatic] = useState(false);
  const runs = useQuery({ queryKey: ["runs"], queryFn: listRuns, refetchInterval: 3000 });

  const wanted = search.trim().toLowerCase();
  const inScope = (runs.data ?? []).filter(
    (run) =>
      (showReplays || run.mode !== "replay") &&
      (showAutomatic || !["test", "search"].includes(run.mode)) &&
      `${run.id} ${run.agent_name} ${requestText(run.input)}`.toLowerCase().includes(wanted),
  );
  const visible = inScope.filter(FILTERS[filter]);

  return (
    <main className="mx-auto max-w-6xl px-6 py-8">
      <PageHeader>
        {runs.data && runs.data.length > 0 && (
          <div className="flex gap-3">
            <TourButton />
            {!IS_DEMO && <SampleButton />}
          </div>
        )}
      </PageHeader>
      {IS_DEMO && <DemoNote />}

      {runs.error && (
        <p role="alert" className="mt-6 rounded border border-fail/50 px-4 py-3 text-fail">
          {runs.error.message}
        </p>
      )}
      {runs.data?.length === 0 && <NoRunsYet />}
      {runs.data && runs.data.length > 0 && (
        <>
          <div className="mt-8 flex flex-wrap items-center gap-x-6 gap-y-3">
            <div role="group" aria-label="Filter by outcome" className="flex rounded border border-seam">
              {(Object.keys(FILTERS) as Filter[]).map((name) => (
                <button
                  key={name}
                  type="button"
                  aria-pressed={filter === name}
                  onClick={() => setFilter(name)}
                  className="px-3 py-1.5 text-dim hover:text-ink aria-pressed:bg-raised aria-pressed:text-ink"
                >
                  {name} <span className="tabular-nums">{inScope.filter(FILTERS[name]).length}</span>
                </button>
              ))}
            </div>
            <label className="flex min-w-64 flex-1 items-center gap-2 rounded border border-seam bg-panel px-3 py-1.5 focus-within:border-beam">
              <Search aria-hidden size={16} className="text-dim" />
              <input
                type="search"
                aria-label="Search runs"
                placeholder="Search by id, agent or request"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                className="w-full bg-transparent outline-none placeholder:text-dim"
              />
            </label>
            <Toggle label="Show replays" on={showReplays} onChange={setShowReplays} />
            <Toggle label="Show automatic runs" on={showAutomatic} onChange={setShowAutomatic} />
          </div>
          {visible.length > 0 ? (
            <RunsTable runs={visible} />
          ) : (
            <p className="mt-12 text-center text-dim">No runs match. Clear the search or pick All.</p>
          )}
        </>
      )}
    </main>
  );
}

function DemoNote() {
  return (
    <p className="mt-6 max-w-3xl text-dim">
      This online demo shows recorded runs of a shop's support agent. The runs came from a real AI model,
      but nothing runs here.{" "}
      <a
        href="https://github.com/navignareddy/agent-flight-recorder#readme"
        className="text-beam underline underline-offset-4"
      >
        Install it on your own computer
      </a>{" "}
      to fork runs and record your own.
    </p>
  );
}

function Toggle({ label, on, onChange }: { label: string; on: boolean; onChange: (on: boolean) => void }) {
  return (
    <label className="flex items-center gap-2">
      <input type="checkbox" checked={on} onChange={(event) => onChange(event.target.checked)} className="accent-beam" />
      {label}
    </label>
  );
}

function RunsTable({ runs }: { runs: RunSummary[] }) {
  return (
    <div className="mt-4 overflow-x-auto">
      <table className="w-full min-w-3xl border-collapse text-left">
        <thead className="border-b border-seam">
          <tr className="label *:py-2 *:pr-6 *:font-semibold">
            <th>Outcome</th>
            <th>Run</th>
            <th className="w-full">Request</th>
            <th className="text-right">Steps</th>
            <th className="text-right">Duration</th>
            <th>Started</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={run.id} className="relative border-b border-seam/60 *:py-3 *:pr-6 hover:bg-panel">
              <td className="whitespace-nowrap">
                <OutcomeBadge run={run} />
              </td>
              <td className="whitespace-nowrap">
                {/* The link stretches over the row, so the whole row can be clicked. */}
                <Link to={`/runs/${run.id}`} className="font-mono text-sm after:absolute after:inset-0">
                  {run.id}
                </Link>
                <div className="flex items-center gap-1.5 text-sm text-dim">
                  {run.mode === "replay" ? (
                    <>
                      <Repeat aria-hidden size={13} /> Replay of {run.parent_run_id}
                    </>
                  ) : run.mode === "search" ? (
                    <>
                      <Crosshair aria-hidden size={13} /> Root-cause search
                    </>
                  ) : run.mode === "test" ? (
                    <>
                      <FlaskConical aria-hidden size={13} /> Live test run
                    </>
                  ) : run.fork ? (
                    <>
                      <GitBranch aria-hidden size={13} /> Fork of {run.parent_run_id ?? "another run"} at step {run.fork.step}
                    </>
                  ) : (
                    run.agent_name
                  )}
                </div>
              </td>
              <td>
                <div className="line-clamp-2 text-dim">{requestText(run.input)}</div>
              </td>
              <td className="text-right tabular-nums">{run.step_count}</td>
              <td className="text-right whitespace-nowrap tabular-nums">{formatDuration(run.duration_ms)}</td>
              <td className="whitespace-nowrap">{formatTime(run.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function NoRunsYet() {
  return (
    <section className="mt-16 max-w-2xl">
      <h2 className="text-2xl font-semibold">See where an agent went wrong</h2>
      <p className="mt-3 text-lg text-dim">
        The sample is a real run of a shop's support agent. The order was past the 30-day limit, but the
        agent promised a refund anyway. Open it and step through what happened.
      </p>
      <div className="mt-6 flex gap-3">
        <TourButton primary />
        <SampleButton />
      </div>
      <p className="mt-10 text-dim">To record runs of your own, use this in Terminal. They appear here.</p>
      <code className="mt-2 block rounded border border-seam bg-panel px-4 py-3 font-mono text-sm">
        {RECORD_COMMAND}
      </code>
    </section>
  );
}
