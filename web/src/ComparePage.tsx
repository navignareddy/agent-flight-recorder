import { useQuery } from "@tanstack/react-query";
import { diffWordsWithSpace } from "diff";
import { ArrowLeft } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import { getRun, type Json, type Run, type Step } from "./api";
import { entryTitle } from "./FlightDeck";
import { messageIn } from "./StepView";
import { changesBetween, pairSteps, type Change, type Pair } from "./timeline";
import { Notice, OutcomeBadge } from "./ui";

export function ComparePage() {
  const id = useParams().id!;
  const fork = useQuery({
    queryKey: ["run", id],
    queryFn: () => getRun(id),
    refetchInterval: (query) => (query.state.data?.status === "running" ? 1000 : false),
  });
  const parentId = fork.data?.parent_run_id;
  const original = useQuery({
    queryKey: ["run", parentId],
    queryFn: () => getRun(parentId!),
    enabled: Boolean(parentId),
  });
  const error = fork.error ?? original.error;
  if (error) return <Notice title="These runs could not be compared.">{error.message}</Notice>;
  if (fork.data && !(fork.data.fork && parentId)) {
    return <Notice title="There is nothing to compare.">Only a fork can be compared with its original.</Notice>;
  }
  if (!fork.data || !original.data) return null;
  return <Comparison original={original.data} fork={fork.data} />;
}

function Comparison({ original, fork }: { original: Run; fork: Run }) {
  const { step: forkStep, edit } = fork.fork!;
  const pairs = pairSteps(original.steps, fork.steps, forkStep);
  const later = pairs.slice(forkStep);
  const firstDifferent = later.findIndex((pair) => !samePair(pair));
  const changed = original.steps[forkStep - 1]!;
  const changes = edit ? changesBetween(changed[edit.field], edit.value) : [];

  return (
    <div className="min-w-4xl">
      <header className="flex items-center gap-4 border-b border-seam bg-panel px-5 py-3">
        <Link to={`/runs/${fork.id}`} aria-label="Back to the fork" className="rounded p-1 text-dim hover:text-ink">
          <ArrowLeft size={20} />
        </Link>
        <h1 className="font-label text-2xl font-semibold">Original and fork</h1>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-6">
        <div className="grid grid-cols-2 gap-6">
          <RunHeading title="Original" run={original} />
          <RunHeading title="Fork" run={fork} />
        </div>

        <section className="mt-7">
          <h2 className="text-lg font-semibold">
            {edit
              ? `The change: what step ${forkStep}, ${entryTitle({ type: "step", step: changed })}, ${edit.field === "output" ? "returned" : "was asked"}`
              : `Nothing was changed. Step ${forkStep} and everything after it ran again.`}
          </h2>
          {changes.map((change) => <ChangeRow key={change.path.join(".")} change={change} />)}
        </section>

        <section className="mt-9">
          <h2 className="text-lg font-semibold">What happened next</h2>
          <p className="mt-1 text-dim">
            {forkStep > 1 && (forkStep === 2 ? "Step 1 is the same in both. " : `Steps 1 to ${forkStep - 1} are the same in both. `)}
            One fork can come out well by luck, because the model's answers vary.
          </p>
          <div className="mt-4 space-y-4">
            {(edit ? later : pairs.slice(forkStep - 1)).map((pair, index) => (
              <PairRow key={index} pair={pair} first={Boolean(edit) && index === firstDifferent} />
            ))}
            <Row>
              <Result run={original} />
              <Result run={fork} />
            </Row>
          </div>
        </section>
      </main>
    </div>
  );
}

function RunHeading({ title, run }: { title: string; run: Run }) {
  return (
    <div>
      <div className="label">{title}</div>
      <OutcomeBadge run={run} large />{" "}
      <Link to={`/runs/${run.id}`} className="ml-2 font-mono text-sm underline underline-offset-4">
        {run.id}
      </Link>
    </div>
  );
}

const Row = ({ children }: { children: ReactNode }) => <div className="grid grid-cols-2 gap-6">{children}</div>;

const CARD = "min-w-0 rounded border border-seam bg-panel px-4 py-3 break-words whitespace-pre-wrap";

export function ChangeRow({ change }: { change: Change }) {
  const parts = diffWordsWithSpace(asText(change.before), asText(change.after));
  const side = (hidden: "added" | "removed", mark: string) => (
    <div className={CARD}>
      {change.path.length > 0 && <div className="mb-1 font-mono text-sm text-dim">{change.path.join(".")}</div>}
      {parts.map((part, index) =>
        part[hidden] ? null : part.added || part.removed ? (
          <mark key={index} className={`rounded-xs text-ink ${mark}`}>{part.value}</mark>
        ) : (
          part.value
        ),
      )}
    </div>
  );
  return (
    <div className="mt-3">
      <Row>
        {side("added", "bg-fail/35")}
        {side("removed", "bg-pass/30")}
      </Row>
    </div>
  );
}

function PairRow({ pair, first }: { pair: Pair; first: boolean }) {
  return (
    <div>
      {first && <div className="mb-1.5 font-label text-lg font-semibold text-drift">First difference after the change</div>}
      <Row>
        <StepCard step={pair.left} missing="The original had no step here." highlight={first} />
        <StepCard step={pair.right} missing="The fork had no step here." highlight={first} />
      </Row>
    </div>
  );
}

function StepCard({ step, missing, highlight }: { step: Step | null; missing: string; highlight: boolean }) {
  const border = highlight ? "border-drift/70" : "";
  if (!step) return <div className={`${CARD} ${border} text-dim`}>{missing}</div>;
  return (
    <div className={`${CARD} ${border}`}>
      <div className="mb-1 flex justify-between text-sm font-medium text-dim">
        <span>
          {step.index}. {entryTitle({ type: "step", step })}
        </span>
        {step.source === "simulated" && <span className="text-drift">simulated</span>}
      </div>
      {step.error ? `${step.error.type}: ${step.error.message}` : answerText(step)}
    </div>
  );
}

function Result({ run }: { run: Run }) {
  return (
    <div className={CARD}>
      <div className="mb-1 text-sm font-medium text-dim">Result</div>
      {run.error
        ? `${run.error.type}: ${run.error.message}`
        : run.divergence
          ? `Stopped at step ${run.divergence.step}: ${run.divergence.reason}`
          : run.status === "running"
            ? "Still running"
            : asText(run.output)}
    </div>
  );
}

function samePair({ left, right }: Pair): boolean {
  return Boolean(left && right) && left!.error?.message === right!.error?.message && answerText(left!) === answerText(right!);
}

/** What a step answered, without details such as token counts that differ every time. */
function answerText(step: Step): string {
  const message = step.kind === "llm" ? messageIn(step.output) : null;
  if (!message) return asText(step.output);
  const calls = (message.tool_calls ?? []).map(
    (call) => `${call.function.name}(${JSON.stringify(call.function.arguments)})`,
  );
  return [message.content, ...calls].filter(Boolean).join("\n");
}

function asText(value: Json): string {
  if (typeof value === "string") return value;
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return Object.entries(value)
      .map(([key, item]) => `${key}: ${typeof item === "string" ? item : JSON.stringify(item)}`)
      .join("\n");
  }
  return JSON.stringify(value);
}
