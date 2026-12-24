import { useMutation } from "@tanstack/react-query";
import { GitBranch } from "lucide-react";
import { useId, useState } from "react";
import { useNavigate } from "react-router";

import { forkRun, type Edit, type Json, type Run, type Step } from "./api";
import { messageIn, messagesIn, SPEAKERS } from "./StepView";
import { isObject, sameJson, type Path } from "./timeline";
import { Button } from "./ui";

type Props = { run: Run; step: Step; onCancel: () => void };

/** Change what a step returned or was asked, then run the agent live from there. */
export function EditForm({ run, step, onCancel }: Props) {
  const [field, setField] = useState<Edit["field"]>("output");
  const [draft, setDraft] = useState<Json>(step.output);
  const [json, setJson] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const navigate = useNavigate();
  const fork = useMutation({
    mutationFn: (edit: Edit | null) =>
      forkRun(run.mode === "replay" ? run.parent_run_id! : run.id, step.index, edit),
    onSuccess: ({ id }) => navigate(`/runs/${id}`),
  });

  const pick = (next: Edit["field"]) => {
    setField(next);
    setDraft(step[next]);
    setJson(null);
    setProblem(null);
  };
  const submit = () => {
    let value = draft;
    if (json !== null) {
      try {
        value = JSON.parse(json);
      } catch {
        setProblem("This is not valid JSON. Check for a missing quote, comma or bracket.");
        return;
      }
    }
    if (sameJson(value, step[field])) {
      setProblem("Nothing is changed yet. Edit the text, or use “Run again unchanged”.");
      return;
    }
    setProblem(null);
    fork.mutate({ field, value });
  };

  const places = editablePlaces(step, field);
  const asJson = json !== null || places.length === 0;
  const reused = step.index === 1 ? "No earlier steps are reused." : step.index === 2 ? "Step 1 is reused." : `Steps 1 to ${step.index - 1} are reused.`;

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      {(step.kind === "llm" || step.kind === "tool") && (
        <div role="group" aria-label="What to change" className="mb-5 inline-flex rounded border border-seam">
          {(["output", "input"] as const).map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={field === name}
              onClick={() => pick(name)}
              className="px-3 py-1.5 text-dim hover:text-ink aria-pressed:bg-raised aria-pressed:text-ink"
            >
              {name === "output" ? "What it returned" : "What it was asked"}
            </button>
          ))}
        </div>
      )}
      {asJson ? (
        <TextBox
          label="JSON"
          mono
          value={json ?? JSON.stringify(draft, null, 2)}
          onChange={setJson}
        />
      ) : (
        <div className="space-y-4">
          {places.map(({ label, path }) => (
            <TextBox
              key={path.join(".")}
              label={label}
              value={String(valueAt(draft, path))}
              onChange={(text) => setDraft(replaceAt(draft, path, text))}
            />
          ))}
          <button
            type="button"
            onClick={() => setJson(JSON.stringify(draft, null, 2))}
            className="text-beam underline underline-offset-4"
          >
            Edit everything as JSON
          </button>
        </div>
      )}
      {field === "input" && step.kind === "llm" && (
        <p className="mt-4 text-dim">This changes only this one question. Later ones use the agent's own text.</p>
      )}
      <p className="mt-4 text-dim">
        {reused} Everything after step {step.index} runs live
        {typeof run.config.model === "string" && ` on ${run.config.model}`}. Tools that change the outside
        world are simulated.
      </p>
      {(problem ?? fork.error) && (
        <p role="alert" className="mt-4 text-fail">{problem ?? fork.error?.message}</p>
      )}
      <div className="mt-5 flex flex-wrap gap-3">
        <Button type="submit" primary disabled={fork.isPending}>
          <GitBranch aria-hidden size={16} /> Fork from step {step.index}
        </Button>
        <Button onClick={() => fork.mutate(null)} disabled={fork.isPending}>
          Run again unchanged
        </Button>
        <Button onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

type TextBoxProps = { label: string; value: string; onChange: (text: string) => void; mono?: boolean };

function TextBox({ label, value, onChange, mono = false }: TextBoxProps) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="label mb-1 block">{label}</label>
      <textarea
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        spellCheck={!mono}
        className={`field-sizing-content max-h-[55dvh] min-h-11 w-full resize-y rounded border border-seam bg-panel px-3 py-2 focus:border-beam focus:outline-none ${mono ? "font-mono text-sm" : ""}`}
      />
    </div>
  );
}

/** The texts worth offering as plain boxes. Everything else can be changed as JSON. */
function editablePlaces(step: Step, field: Edit["field"]): { label: string; path: Path }[] {
  const value = step[field];
  if (step.kind === "llm") {
    if (field === "input") {
      return (messagesIn(value) ?? []).flatMap((message, index) =>
        message.content
          ? [{ label: SPEAKERS[message.role] ?? `Result of ${message.tool_name ?? message.role}`, path: ["messages", index, "content"] }]
          : [],
      );
    }
    return messageIn(value)?.content ? [{ label: "Answer", path: ["message", "content"] }] : [];
  }
  if (typeof value === "string") return [{ label: "Value", path: [] }];
  if (!isObject(value)) return [];
  return Object.keys(value)
    .filter((key) => typeof value[key] === "string")
    .map((key) => ({ label: key, path: [key] }));
}

function valueAt(value: Json, path: Path): Json {
  return path.reduce<Json>((inner, key) => (inner as Record<string | number, Json>)[key]!, value);
}

function replaceAt(value: Json, path: Path, text: string): Json {
  if (path.length === 0) return text;
  const [key, ...rest] = path as [string | number, ...Path];
  const copy = structuredClone(value) as Record<string | number, Json>;
  copy[key] = replaceAt(copy[key]!, rest, text);
  return copy as Json;
}
