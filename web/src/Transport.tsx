import { ChevronFirst, ChevronLast, ChevronLeft, ChevronRight, Pause, Play } from "lucide-react";
import { useEffect, useLayoutEffect, useState, type ReactNode } from "react";

import type { Run } from "./api";
import { entryTitle } from "./FlightDeck";
import { problemsAt, type Entry } from "./timeline";
import { formatDuration } from "./ui";

const SECONDS_PER_STEP = 1.5;

type Props = { run: Run; entries: Entry[]; position: number; onMove: (position: number) => void };

/** Player controls. Bar height shows how long each step took, on a log scale. */
export function Transport({ run, entries, position, onMove }: Props) {
  const last = entries.length - 1;
  const [wantsToPlay, setPlaying] = useState(false);
  const playing = wantsToPlay && position < last;

  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => {
      onMove(position + 1);
      if (position + 1 === last) setPlaying(false);
    }, SECONDS_PER_STEP * 1000);
    return () => clearTimeout(timer);
  }, [playing, position, last, onMove]);

  const move = (next: number) => {
    setPlaying(false);
    onMove(next);
  };
  const togglePlay = () => {
    if (!playing && position === last) onMove(0);
    setPlaying(!playing);
  };

  // A layout effect, so that a key pressed right after a step appears moves on from that step.
  useLayoutEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement;
      if (target.closest("input, textarea, select")) return;
      // Space on a focused button or link should press it, as usual.
      if (event.key === " " && target.closest("button, a, summary")) return;
      const actions: Record<string, () => void> = {
        ArrowLeft: () => move(position - 1),
        ArrowRight: () => move(position + 1),
        Home: () => move(0),
        End: () => move(last),
        " ": togglePlay,
      };
      const action = actions[event.key];
      if (action) {
        event.preventDefault();
        action();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const entry = entries[position]!;
  return (
    <footer className="flex items-center gap-6 border-t border-seam bg-panel px-5 py-3">
      <div className="flex items-center gap-1">
        <Control label="First" onClick={() => move(0)} disabled={position === 0}>
          <ChevronFirst size={20} />
        </Control>
        <Control label="Previous" onClick={() => move(position - 1)} disabled={position === 0}>
          <ChevronLeft size={20} />
        </Control>
        <Control label={playing ? "Pause" : "Play"} onClick={togglePlay}>
          {playing ? <Pause size={20} /> : <Play size={20} />}
        </Control>
        <Control label="Next" onClick={() => move(position + 1)} disabled={position === last}>
          <ChevronRight size={20} />
        </Control>
        <Control label="Last" onClick={() => move(last)} disabled={position === last}>
          <ChevronLast size={20} />
        </Control>
      </div>
      <div className="flex h-12 flex-1 items-end gap-1">
        {entries.map((item, index) => {
          const problem = problemsAt(run, item).length > 0 || (item.type === "result" && run.status === "error");
          const diverged = run.divergence?.step === index;
          const color = diverged ? "bg-drift" : problem ? "bg-fail" : index === position ? "bg-beam" : "bg-seam";
          const time = item.type === "step" ? formatDuration(item.step.latency_ms) : "";
          return (
            <button
              key={index}
              type="button"
              tabIndex={-1}
              aria-hidden
              title={`${entryTitle(item)} ${time}`}
              onClick={() => move(index)}
              className="group flex h-full flex-1 flex-col justify-end border-b-2 border-transparent pb-1 data-[here=true]:border-beam"
              data-here={index === position}
            >
              <span className={`rounded-t-sm ${color} group-hover:brightness-125`} style={{ height: `${barHeight(item)}%` }} />
            </button>
          );
        })}
      </div>
      <p className="w-36 text-right tabular-nums" aria-live="polite">
        {entry.type === "step" ? `Step ${position} of ${run.steps.length}` : entryTitle(entry)}
      </p>
    </footer>
  );
}

function barHeight(entry: Entry): number {
  const smallest = 12;
  if (entry.type !== "step") return smallest;
  // From 1 ms (shortest bar) to 100 s (full height).
  const share = Math.log10(Math.max(entry.step.latency_ms, 1)) / 5;
  return smallest + Math.min(share, 1) * (100 - smallest);
}

type ControlProps = { label: string; onClick: () => void; disabled?: boolean; children: ReactNode };

function Control({ label, onClick, disabled, children }: ControlProps) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className="rounded p-1.5 hover:bg-raised disabled:opacity-35 disabled:hover:bg-transparent"
    >
      {children}
    </button>
  );
}
