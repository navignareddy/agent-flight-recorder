import type { Check, Run, Step } from "./api";

/** What the timeline lists: the request, each recorded step, then the result. The position in
 * the list equals the step number, so the result sits at `steps.length + 1`. */
export type Entry = { type: "input" } | { type: "step"; step: Step } | { type: "result" };

export function entriesOf(run: Run): Entry[] {
  return [
    { type: "input" },
    ...run.steps.map((step) => ({ type: "step" as const, step })),
    { type: "result" },
  ];
}

export function checkText(check: Check): string {
  const place = check.path ? `“${check.path}”` : "The result";
  switch (check.type) {
    case "tool_called":
      return `Should call ${check.tool}`;
    case "tool_not_called":
      return `Should not call ${check.tool}`;
    case "output_matches": {
      const exact = /^\^(\w+)\$$/.exec(check.pattern ?? "");
      return exact ? `${place} should be ${exact[1]}` : `${place} should match ${check.pattern}`;
    }
    case "output_not_matches":
      return `${place} should not match ${check.pattern}`;
    default:
      return check.type;
  }
}

/** The failed checks and errors that can be seen at one entry of the timeline. */
export function problemsAt(run: Run, entry: Entry): string[] {
  const failed = run.failed_checks ?? [];
  if (entry.type === "input") return [];
  if (entry.type === "result") {
    return failed
      .filter((check) => check.type.startsWith("output_"))
      .map((check) => `Failed check: ${checkText(check)}`);
  }
  const { step } = entry;
  const forbidden = failed.filter(
    (check) => check.type === "tool_not_called" && step.kind === "tool" && check.tool === step.name,
  );
  return forbidden.map((check) => `Failed check: ${checkText(check)}`);
}

export function sameCheck(a: Check, b: Check): boolean {
  return a.type === b.type && a.tool === b.tool && a.path === b.path && a.pattern === b.pattern;
}

/** Where to open a run: at the divergence, else at the first problem, else at the start. */
export function startingPosition(run: Run): number {
  if (run.divergence) return Math.min(run.divergence.step, run.steps.length + 1);
  if (run.status === "error") return run.steps.length + 1;
  const position = entriesOf(run).findIndex((entry) => problemsAt(run, entry).length > 0);
  return Math.max(position, 0);
}
