import { useMutation } from "@tanstack/react-query";
import { Check, CircleDashed, CircleSlash, Flag, OctagonX, Split, X, type LucideIcon } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router";

import { loadSample, type Json, type RunSummary } from "./api";

export type Outcome = "running" | "passed" | "failed" | "crashed" | "diverged" | "finished";

export function outcomeOf(run: RunSummary): Outcome {
  if (run.status === "running") return "running";
  if (run.status === "diverged") return "diverged";
  if (run.status === "error") return "crashed";
  return run.verdict ?? "finished";
}

const OUTCOMES: Record<Outcome, { label: string; icon: LucideIcon; color: string }> = {
  running: { label: "Running", icon: CircleDashed, color: "text-beam" },
  passed: { label: "Passed", icon: Check, color: "text-pass" },
  failed: { label: "Failed", icon: X, color: "text-fail" },
  crashed: { label: "Crashed", icon: OctagonX, color: "text-fail" },
  diverged: { label: "Diverged", icon: Split, color: "text-drift" },
  finished: { label: "Not judged", icon: Flag, color: "text-dim" },
};

export function OutcomeBadge({ run, large = false, small = false }: { run: RunSummary; large?: boolean; small?: boolean }) {
  const { label, icon: Icon, color } = OUTCOMES[outcomeOf(run)];
  return (
    <span
      className={`inline-flex items-center gap-1.5 font-label font-semibold ${color} ${large ? "text-2xl" : small ? "text-base" : "text-lg"}`}
    >
      <Icon aria-hidden size={large ? 22 : small ? 15 : 17} strokeWidth={2.5} />
      {label}
    </span>
  );
}

export function Button({
  primary = false,
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { primary?: boolean }) {
  const look = primary
    ? "bg-beam text-hull hover:bg-ink"
    : "border border-seam bg-raised text-ink hover:border-dim";
  return (
    <button
      type="button"
      className={`inline-flex items-center gap-2 rounded px-3.5 py-1.5 font-medium whitespace-nowrap disabled:opacity-50 ${look} ${className}`}
      {...props}
    />
  );
}

export function SampleButton({ primary = false }: { primary?: boolean }) {
  const navigate = useNavigate();
  const sample = useMutation({
    mutationFn: loadSample,
    onSuccess: ({ id }) => navigate(`/runs/${id}`),
  });
  return (
    <span className="inline-flex items-center gap-3">
      {sample.error && <span role="alert" className="text-fail">{sample.error.message}</span>}
      <Button primary={primary} onClick={() => sample.mutate()} disabled={sample.isPending}>
        Load sample failure
      </Button>
    </span>
  );
}

export function PageHeader({ children }: { children?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-center gap-x-8 gap-y-4">
      <h1 className="font-label text-3xl font-semibold">Agent Flight Recorder</h1>
      <nav aria-label="Pages" className="flex gap-5 text-lg">
        {[["/", "Runs"], ["/tests", "Tests"]].map(([to, name]) => (
          <NavLink
            key={to}
            to={to!}
            className="border-b-2 border-transparent text-dim hover:text-ink aria-[current]:border-beam aria-[current]:text-ink"
          >
            {name}
          </NavLink>
        ))}
      </nav>
      <div className="ml-auto">{children}</div>
    </header>
  );
}

export function Notice({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <main className="mx-auto max-w-xl px-6 py-24">
      <CircleSlash aria-hidden className="mb-4 text-dim" />
      <h1 className="text-xl font-semibold">{title}</h1>
      {children && <div className="mt-2 text-dim">{children}</div>}
      <Link to="/" className="mt-6 inline-block text-beam underline underline-offset-4">
        Back to all runs
      </Link>
    </main>
  );
}

export function formatDuration(ms: number | null): string {
  if (ms === null) return "–";
  if (ms < 1) return "<1 ms";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export function requestText(input: Json): string {
  if (input && typeof input === "object" && !Array.isArray(input) && typeof input.message === "string") {
    return input.message;
  }
  return JSON.stringify(input);
}
