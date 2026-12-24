import { diffWordsWithSpace } from "diff";
import { GitBranch, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import type { Json, Run, Step } from "./api";
import { EditForm } from "./EditForm";
import { entryTitle } from "./FlightDeck";
import { isObject, problemsAt, type Entry } from "./timeline";
import { Button, requestText } from "./ui";

export type Message = { role: string; content?: string; tool_name?: string; tool_calls?: ToolCall[] };
type ToolCall = { function: { name: string; arguments: Json } };

export function StepView({ run, entry, position }: { run: Run; entry: Entry; position: number }) {
  const [raw, setRaw] = useState(false);
  const [editing, setEditing] = useState(false);
  const diverged = run.divergence?.step === position;
  const problems = problemsAt(run, entry);
  const forkable = entry.type === "step" && ["completed", "error"].includes(run.status);
  return (
    <article className="mx-auto max-w-4xl">
      <header className="mb-5 flex items-baseline gap-3">
        <h2 className="text-2xl font-semibold">{entryTitle(entry)}</h2>
        {entry.type === "step" && <StepNote step={entry.step} />}
        {!diverged && !editing && (
          <label className="ml-auto flex items-center gap-2 text-dim">
            <input type="checkbox" checked={raw} onChange={(event) => setRaw(event.target.checked)} className="accent-beam" />
            Raw JSON
          </label>
        )}
      </header>
      {problems.map((problem) => (
        <p key={problem} className="mb-5 flex items-center gap-2 text-fail">
          <TriangleAlert aria-hidden size={18} /> {problem}
        </p>
      ))}
      {editing && entry.type === "step" ? (
        <EditForm run={run} step={entry.step} onCancel={() => setEditing(false)} />
      ) : diverged ? (
        <Difference expected={run.divergence!.expected} actual={run.divergence!.actual} />
      ) : (
        <EntryBody run={run} entry={entry} position={position} raw={raw} />
      )}
      {forkable && !editing && (
        <Button data-tour="fork" onClick={() => setEditing(true)}>
          <GitBranch aria-hidden size={16} /> Edit and fork from here
        </Button>
      )}
    </article>
  );
}

function StepNote({ step }: { step: Step }) {
  if (step.source === "recorded") return <span className="text-dim">Reused from the original run</span>;
  if (step.source === "edited") return <span className="text-beam">Changed in this fork</span>;
  if (step.source === "simulated") return <span className="text-drift">Simulated. Nothing outside was changed.</span>;
  if (step.effect === "write") return <span className="text-drift">Changes the outside world. Never run in a replay or fork.</span>;
  if (step.effect === "read") return <span className="text-dim">Only reads</span>;
  if (step.output_tokens !== null) {
    return <span className="text-dim">{step.input_tokens} tokens in, {step.output_tokens} out</span>;
  }
  return null;
}

type BodyProps = { run: Run; entry: Entry; position: number; raw: boolean };

function EntryBody({ run, entry, position, raw }: BodyProps) {
  if (entry.type === "input") {
    return raw ? <JsonBlock value={run.input} /> : <Prose>{requestText(run.input)}</Prose>;
  }
  if (entry.type === "result") {
    if (run.error) return <ErrorBlock error={run.error} />;
    return <Fields value={run.output} raw={raw} />;
  }

  const { step } = entry;
  const answer = step.error ? <ErrorBlock error={step.error} /> : null;
  if (step.kind === "time" || step.kind === "random") {
    return <Section title="Recorded value">{answer ?? <JsonBlock value={step.output} />}</Section>;
  }
  const messages = messagesIn(step.input);
  const reply = messageIn(step.output);
  if (step.kind === "llm" && messages && !raw) {
    // Each request repeats the whole conversation, so point out what is new.
    const previous = run.steps.slice(0, position - 1).findLast((other) => other.kind === "llm");
    const seen = previous ? (messagesIn(previous.input)?.length ?? 0) : 0;
    return (
      <>
        {/* The answer comes first, because the conversation can fill the screen. */}
        <Section title="What the model answered">
          {answer ?? (reply ? <MessageBlock message={reply} /> : <JsonBlock value={step.output} />)}
        </Section>
        <Section title="What it was told">
          <Conversation messages={messages} seen={Math.min(seen, messages.length)} />
        </Section>
      </>
    );
  }
  return (
    <>
      <Section title="Input"><Fields value={step.input} raw={raw} /></Section>
      <Section title="Output">{answer ?? <Fields value={step.output} raw={raw} />}</Section>
    </>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mb-7">
      <h3 className="label mb-2">{title}</h3>
      {children}
    </section>
  );
}

function Conversation({ messages, seen }: { messages: Message[]; seen: number }) {
  const [showEarlier, setShowEarlier] = useState(false);
  const shown = showEarlier ? messages : messages.slice(seen);
  return (
    <div className="space-y-3">
      {seen > 0 && (
        <button
          type="button"
          aria-expanded={showEarlier}
          onClick={() => setShowEarlier(!showEarlier)}
          className="text-beam underline underline-offset-4"
        >
          {showEarlier ? "Hide" : "Show"} {seen} earlier {seen === 1 ? "message" : "messages"}
        </button>
      )}
      {shown.map((message, index) => <MessageBlock key={index} message={message} />)}
    </div>
  );
}

export const SPEAKERS: Record<string, string> = {
  system: "Instructions",
  user: "User",
  assistant: "Model",
};

function MessageBlock({ message }: { message: Message }) {
  const speaker = message.role === "tool" ? `Result of ${message.tool_name ?? "a tool"}` : (SPEAKERS[message.role] ?? message.role);
  const parsed = message.role === "tool" ? parseObject(message.content) : null;
  return (
    <div className="rounded border border-seam bg-panel px-4 py-3">
      <div className="mb-1 text-sm font-medium text-dim">{speaker}</div>
      {parsed ? <FieldList value={parsed} /> : message.content && <p className="whitespace-pre-wrap">{message.content}</p>}
      {message.tool_calls?.map((call, index) => (
        <p key={index} className="font-mono text-sm break-words">
          {call.function.name}({JSON.stringify(call.function.arguments)})
        </p>
      ))}
    </div>
  );
}

function Prose({ children }: { children: ReactNode }) {
  return <p className="rounded border border-seam bg-panel px-4 py-3 text-lg whitespace-pre-wrap">{children}</p>;
}

function Fields({ value, raw }: { value: Json; raw: boolean }) {
  if (raw || !isObject(value)) return <JsonBlock value={value} />;
  return (
    <div className="rounded border border-seam bg-panel px-4 py-3">
      <FieldList value={value} />
    </div>
  );
}

function FieldList({ value }: { value: { [key: string]: Json } }) {
  return (
    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-6 gap-y-1.5">
      {Object.entries(value).map(([key, item]) => (
        <div key={key} className="contents">
          <dt className="font-mono text-sm leading-6 text-dim">{key}</dt>
          <dd className="break-words whitespace-pre-wrap">
            {typeof item === "string" ? item : <span className="font-mono text-sm">{JSON.stringify(item)}</span>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function JsonBlock({ value }: { value: Json }) {
  return (
    <pre className="rounded border border-seam bg-panel px-4 py-3 font-mono text-sm break-words whitespace-pre-wrap">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

function ErrorBlock({ error }: { error: { type: string; message: string } }) {
  return (
    <div className="rounded border border-fail/50 bg-panel px-4 py-3">
      <div className="font-mono text-sm text-fail">{error.type}</div>
      <p className="mt-1 break-words whitespace-pre-wrap">{error.message}</p>
    </div>
  );
}

function Difference({ expected, actual }: { expected: Json; actual: Json }) {
  const first = useRef<HTMLElement>(null);
  const parts = useMemo(
    () => (expected === null || actual === null ? [] : diffWordsWithSpace(pretty(expected), pretty(actual))),
    [expected, actual],
  );
  useEffect(() => {
    first.current?.scrollIntoView({ block: "center" });
  }, []);
  const firstChange = parts.findIndex((part) => part.added || part.removed);

  const side = (title: string, value: Json, hidden: "added" | "removed", mark: string) => (
    <section className="min-w-0">
      <h3 className="label sticky -top-6 bg-hull py-2">{title}</h3>
      {value === null ? (
        <p className="rounded border border-seam bg-panel px-4 py-3 text-dim">Nothing. The agent had stopped, or the recording had ended.</p>
      ) : (
        <pre className="rounded border border-seam bg-panel px-4 py-3 font-mono text-sm break-words whitespace-pre-wrap">
          {parts.length === 0
            ? pretty(value)
            : parts.map((part, index) => {
                if (part[hidden]) return null;
                if (!part.added && !part.removed) return part.value;
                return (
                  <mark key={index} ref={index === firstChange ? first : undefined} className={`rounded-xs text-ink ${mark}`}>
                    {part.value}
                  </mark>
                );
              })}
        </pre>
      )}
    </section>
  );
  return (
    <div className="grid gap-5 xl:grid-cols-2">
      {side("In the recording", expected, "added", "bg-fail/35 line-through")}
      {side("In this replay", actual, "removed", "bg-pass/30")}
    </div>
  );
}

const pretty = (value: Json) => JSON.stringify(value, null, 2);

function parseObject(text: string | undefined): { [key: string]: Json } | null {
  try {
    const value: Json = JSON.parse(text ?? "");
    return isObject(value) ? value : null;
  } catch {
    return null;
  }
}

const isMessage = (value: Json | undefined): boolean => isObject(value) && typeof value.role === "string";

export function messagesIn(input: Json): Message[] | null {
  const messages = isObject(input) ? input.messages : undefined;
  return Array.isArray(messages) && messages.every(isMessage) ? (messages as unknown as Message[]) : null;
}

export function messageIn(output: Json): Message | null {
  const message = isObject(output) ? output.message : undefined;
  return isMessage(message) ? (message as unknown as Message) : null;
}
