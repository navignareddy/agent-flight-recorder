import { diffArrays } from "diff";

import type { Check, Json, Run, Step } from "./api";

/** What the timeline lists: the request, each recorded step, then the result. The position in
 * the list equals the step number, so the result sits at `steps.length + 1`. */
export type Entry = { type: "input" } | { type: "step"; step: Step } | { type: "result" };

export function entriesOf(run: Run): Entry[] {
  return [
    { type: "input" },
    ...run.steps.map((step) => ({ type: "step" as const, step })),
    // A run that is still going has no result yet.
    ...(run.status === "running" ? [] : [{ type: "result" as const }]),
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

/** Where to open a run: at the divergence, else at the first problem, else at the start. A fork
 * opens at its result, and a run in progress at its newest step. */
export function startingPosition(run: Run): number {
  if (run.status === "running") return run.steps.length;
  if (run.divergence) return Math.min(run.divergence.step, run.steps.length + 1);
  if (run.status === "error") return run.steps.length + 1;
  const position = entriesOf(run).findIndex((entry) => problemsAt(run, entry).length > 0);
  if (position === -1) return run.mode === "fork" ? run.steps.length + 1 : 0;
  return position;
}

export type Pair = { left: Step | null; right: Step | null };

/** Line up a run's steps with its fork's. They match one to one up to the fork point. After that
 * the agent may have taken another path, so steps are matched by what they called. */
export function pairSteps(left: Step[], right: Step[], forkStep: number): Pair[] {
  const pairs: Pair[] = [];
  for (let index = 0; index < forkStep; index++) {
    pairs.push({ left: left[index] ?? null, right: right[index] ?? null });
  }
  const key = (step: Step) => `${step.kind} ${step.name}`;
  let a = forkStep;
  let b = forkStep;
  for (const part of diffArrays(left.slice(a).map(key), right.slice(b).map(key))) {
    for (let count = part.value.length; count > 0; count--) {
      pairs.push({
        left: part.added ? null : left[a++]!,
        right: part.removed ? null : right[b++]!,
      });
    }
  }
  return pairs;
}

export const sameJson = (a: Json, b: Json) => JSON.stringify(a) === JSON.stringify(b);

export type Path = (string | number)[];
export type Change = { path: Path; before: Json; after: Json };

/** The smallest parts that differ between two JSON values. */
export function changesBetween(before: Json, after: Json, path: Path = []): Change[] {
  if (sameJson(before, after)) return [];
  if (Array.isArray(before) && Array.isArray(after) && before.length === after.length) {
    return before.flatMap((item, index) => changesBetween(item, after[index]!, [...path, index]));
  }
  if (isObject(before) && isObject(after)) {
    const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
    return [...keys].flatMap((key) =>
      changesBetween(before[key] ?? null, after[key] ?? null, [...path, key]),
    );
  }
  return [{ path, before, after }];
}

export function isObject(value: Json | undefined): value is { [key: string]: Json } {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
