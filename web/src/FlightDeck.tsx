import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Bot, CalendarClock, Dices, Eye, Flag, GitBranch, MessageSquare, PenLine, Repeat, Split, TriangleAlert, X, Check as Tick } from "lucide-react";
import { useCallback, useEffect, useRef } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { getRun, replayRun, type Run, type RunSummary, type Step } from "./api";
import { RootCauseButton } from "./RootCausePage";
import { SaveTestButton } from "./SaveTestDialog";
import { StepView } from "./StepView";
import { checkText, entriesOf, problemsAt, sameCheck, startingPosition, type Entry } from "./timeline";
import { Transport } from "./Transport";
import { Button, formatDuration, formatTime, Notice, OutcomeBadge } from "./ui";

export function FlightDeck() {
  const id = useParams().id!;
  const run = useQuery({
    queryKey: ["run", id],
    queryFn: () => getRun(id),
    refetchInterval: (query) => (query.state.data?.status === "running" ? 1000 : false),
  });
  if (run.error) return <Notice title="This run could not be opened.">{run.error.message}</Notice>;
  if (!run.data) return null;
  return <Deck key={id} run={run.data} />;
}

function Deck({ run }: { run: Run }) {
  const entries = entriesOf(run);
  const last = entries.length - 1;
  const [params, setParams] = useSearchParams();
  const asked = params.get("step");
  const position =
    asked === null || !/^\d+$/.test(asked) ? startingPosition(run) : Math.min(Number(asked), last);
  const goTo = useCallback(
    (next: number) =>
      setParams({ step: String(Math.min(Math.max(next, 0), last)) }, { replace: true }),
    [setParams, last],
  );
  const entry = entries[position]!;

  return (
    <div className="flex h-dvh min-w-5xl flex-col">
      <DeckHeader run={run} />
      <ReplayBanner run={run} onShow={goTo} />
      <ForkBanner run={run} />
      <div className="grid min-h-0 flex-1 grid-cols-[16rem_minmax(0,1fr)_17rem] xl:grid-cols-[18rem_minmax(0,1fr)_20rem]">
        <Timeline run={run} entries={entries} position={position} onSelect={goTo} />
        <main className="min-h-0 overflow-y-auto border-x border-seam p-6" key={position}>
          <StepView run={run} entry={entry} position={position} />
        </main>
        <RunFacts run={run} />
      </div>
      <Transport run={run} entries={entries} position={position} onMove={goTo} />
    </div>
  );
}

function DeckHeader({ run }: { run: Run }) {
  const navigate = useNavigate();
  const queries = useQueryClient();
  const original = run.mode === "replay" ? run.parent_run_id! : run.id;
  const replay = useMutation({
    mutationFn: () => replayRun(original),
    onSuccess: (result) => {
      queries.setQueryData(["run", result.id], result);
      navigate(`/runs/${result.id}`);
    },
  });
  return (
    <header className="flex items-center gap-5 border-b border-seam bg-panel px-5 py-3">
      <Link to="/" aria-label="All runs" className="rounded p-1 text-dim hover:text-ink">
        <ArrowLeft size={20} />
      </Link>
      <h1 className="font-mono">{run.id}</h1>
      <OutcomeBadge run={run} large />
      <span className="text-dim">{run.agent_name}</span>
      <div className="ml-auto flex items-center gap-4">
        {replay.error && <span role="alert" className="text-fail">{replay.error.message}</span>}
        <RootCauseButton run={run} />
        <SaveTestButton run={run} />
        <Button primary data-tour="replay" onClick={() => replay.mutate()} disabled={replay.isPending || run.status === "running"}>
          <Repeat aria-hidden size={16} /> Replay
        </Button>
      </div>
    </header>
  );
}

function ForkBanner({ run }: { run: Run }) {
  if (!run.fork) {
    if (run.mode !== "test") return null;
    return (
      <p role="status" className="border-b border-beam/40 bg-beam/10 px-5 py-2.5">
        One run of a live check. Everything ran live, except that tools that change the outside world were simulated.
      </p>
    );
  }
  const { step, edit } = run.fork;
  const change = edit
    ? `with a change to what ${edit.field === "output" ? "it returned" : "it was asked"}`
    : "with nothing changed";
  return (
    <div role="status" className="flex items-center gap-3 border-b border-beam/40 bg-beam/10 px-5 py-2.5">
      <GitBranch aria-hidden size={18} className="shrink-0 text-beam" />
      <p>
        <strong className="font-semibold">Fork of </strong>
        {run.parent_run_id ? (
          <Link to={`/runs/${run.parent_run_id}`} className="font-mono text-sm underline underline-offset-4">
            {run.parent_run_id}
          </Link>
        ) : (
          "a run that is not in this database"
        )}{" "}
        from step {step}, {change}.{run.status === "running" && " Running live now."}
        {run.divergence && ` It stopped at step ${run.divergence.step}: ${run.divergence.reason}.`}
      </p>
      {run.status !== "running" && run.parent_run_id && (
        <Link to={`/runs/${run.id}/compare`} className="ml-auto whitespace-nowrap text-beam underline underline-offset-4">
          Compare with the original
        </Link>
      )}
    </div>
  );
}

function ReplayBanner({ run, onShow }: { run: Run; onShow: (position: number) => void }) {
  if (run.mode !== "replay" || run.status === "running") return null;
  const original = (
    <Link to={`/runs/${run.parent_run_id}`} className="font-mono text-sm underline underline-offset-4">
      {run.parent_run_id}
    </Link>
  );
  if (run.divergence) {
    const { step, reason } = run.divergence;
    return (
      <div role="status" className="flex items-center gap-3 border-b border-drift/40 bg-drift/10 px-5 py-2.5">
        <Split aria-hidden size={18} className="shrink-0 text-drift" />
        <p>
          <strong className="font-semibold">
            {step > run.steps.length ? "Diverged after the last step" : `Diverged at step ${step}`}:
          </strong>{" "}
          {reason}. The agent's code no longer does what it did in {original}.
        </p>
        <button type="button" onClick={() => onShow(step)} className="ml-auto text-beam underline underline-offset-4">
          Show it
        </button>
      </div>
    );
  }
  return (
    <div role="status" className="flex items-center gap-3 border-b border-pass/40 bg-pass/10 px-5 py-2.5">
      <Tick aria-hidden size={18} className="shrink-0 text-pass" />
      <p>
        <strong className="font-semibold">Exact replay of {original}.</strong> All {run.steps.length} steps
        matched in {formatDuration(run.duration_ms)}, against {formatDuration(run.original.duration_ms)} live.
        No model or tool was called.
      </p>
    </div>
  );
}

export function entryTitle(entry: Entry): string {
  if (entry.type === "input") return "Request";
  if (entry.type === "result") return "Result";
  return { llm: "Model", tool: entry.step.name, time: "Read the clock", random: "Random number" }[entry.step.kind];
}

function EntryIcon({ entry }: { entry: Entry }) {
  const props = { size: 16, "aria-hidden": true };
  if (entry.type === "input") return <MessageSquare {...props} />;
  if (entry.type === "result") return <Flag {...props} />;
  const { kind, effect } = entry.step;
  if (kind === "llm") return <Bot {...props} />;
  if (kind === "time") return <CalendarClock {...props} />;
  if (kind === "random") return <Dices {...props} />;
  return effect === "write" ? <PenLine {...props} /> : <Eye {...props} />;
}

const SOURCE_NOTES: Partial<Record<Step["source"], string>> = {
  recorded: "reused",
  edited: "edited",
  simulated: "simulated",
};

/** Forks made at one step, drawn as branches under it. */
function Branches({ forks, currentId }: { forks: RunSummary[]; currentId: string }) {
  return forks.map((fork) => (
    <Link
      key={fork.id}
      to={`/runs/${fork.id}`}
      aria-current={fork.id === currentId ? "page" : undefined}
      className="ml-12 flex items-center gap-2 border-l border-seam py-1 pr-4 pl-3 hover:bg-panel"
    >
      <GitBranch aria-hidden size={14} className="shrink-0 text-dim" />
      <span className="min-w-0 flex-1 truncate text-sm text-dim">{fork.fork?.edit ? "Edited" : "No change"}</span>
      <OutcomeBadge run={fork} small />
    </Link>
  ));
}

type TimelineProps = {
  run: Run;
  entries: Entry[];
  position: number;
  onSelect: (position: number) => void;
};

function Timeline({ run, entries, position, onSelect }: TimelineProps) {
  const selected = useRef<HTMLButtonElement>(null);
  // The braces matter: newer browsers return a promise here, which React would take for a cleanup.
  useEffect(() => {
    selected.current?.scrollIntoView({ block: "nearest" });
  }, [position]);
  return (
    <nav aria-label="Timeline" className="min-h-0 overflow-y-auto py-3">
      <ol>
        {entries.map((entry, index) => {
          const diverged = run.divergence?.step === index;
          const notReached = run.divergence !== null && index > run.divergence.step;
          const problem =
            problemsAt(run, entry).length > 0 ||
            (entry.type === "result" && run.status === "error");
          return (
            <li key={index}>
              <button
                type="button"
                ref={index === position ? selected : undefined}
                aria-current={index === position ? "step" : undefined}
                onClick={() => onSelect(index)}
                className={`flex w-full items-center gap-3 border-l-3 border-transparent px-4 py-2 text-left hover:bg-panel aria-[current]:border-beam aria-[current]:bg-raised ${notReached ? "opacity-45" : ""}`}
              >
                <span className="w-5 text-right font-mono text-sm text-dim">
                  {entry.type === "step" ? index : ""}
                </span>
                <span className="text-dim">
                  <EntryIcon entry={entry} />
                </span>
                <span className="min-w-0 flex-1 truncate">{entryTitle(entry)}</span>
                {diverged ? (
                  <Split size={16} className="text-drift" aria-label="Diverged here" />
                ) : problem ? (
                  <TriangleAlert size={16} className="text-fail" aria-label="Problem here" />
                ) : (
                  entry.type === "step" && (
                    <span className={`text-sm tabular-nums ${entry.step.source === "edited" ? "text-beam" : "text-dim"}`}>
                      {SOURCE_NOTES[entry.step.source] ?? formatDuration(entry.step.latency_ms)}
                    </span>
                  )
                )}
              </button>
              <Branches forks={run.forks.filter((fork) => fork.fork?.step === index)} currentId={run.id} />
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

function RunFacts({ run }: { run: Run }) {
  const total = (key: "input_tokens" | "output_tokens") =>
    run.steps.reduce((sum, step) => sum + (step.source === "recorded" ? 0 : (step[key] ?? 0)), 0);
  const replayed = run.mode === "replay";
  const facts: [string, string][] = [
    ["Started", formatTime(run.created_at)],
    ["Duration", formatDuration(run.duration_ms)],
    ["Steps", String(run.steps.length)],
    // A replay calls no model, so it uses no tokens. A fork uses them only after the fork point.
    ["Tokens in", replayed ? "0" : total("input_tokens").toLocaleString()],
    ["Tokens out", replayed ? "0" : total("output_tokens").toLocaleString()],
    ...Object.entries(run.config).map(([key, value]): [string, string] => [
      key.charAt(0).toUpperCase() + key.slice(1),
      key === "seed" && run.fork ? String(run.fork.seed) : typeof value === "string" ? value : JSON.stringify(value),
    ]),
  ];
  const judged = run.failed_checks !== null;
  return (
    <aside aria-label="Run facts" className="min-h-0 overflow-y-auto p-5">
      {run.checks.length > 0 && (
        <section className="mb-7">
          <h2 className="label mb-2">Checks</h2>
          <ul className="space-y-2">
            {run.checks.map((check, index) => {
              const failed = run.failed_checks?.some((other) => sameCheck(check, other));
              return (
                <li key={index} className="flex gap-2">
                  {!judged ? (
                    <span className="w-4 shrink-0 text-center text-dim" aria-label="Not judged">–</span>
                  ) : failed ? (
                    <X size={16} aria-label="Failed" className="mt-1 shrink-0 text-fail" />
                  ) : (
                    <Tick size={16} aria-label="Passed" className="mt-1 shrink-0 text-pass" />
                  )}
                  <span className="min-w-0 break-words">{checkText(check)}</span>
                </li>
              );
            })}
          </ul>
        </section>
      )}
      <h2 className="label mb-2">Run facts</h2>
      <dl className="space-y-1.5">
        {facts.map(([name, value]) => (
          <div key={name} className="flex justify-between gap-4">
            <dt className="text-dim">{name}</dt>
            <dd className="min-w-0 truncate tabular-nums" title={value}>{value}</dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}
