import { useMutation } from "@tanstack/react-query";
import { X } from "lucide-react";
import { createContext, useContext, useState, type ReactNode } from "react";
import { useNavigate } from "react-router";

import { loadSample } from "./api";
import { Button } from "./ui";

type Stop = {
  /** The position on the sample's timeline to open. */
  step: number;
  /** The element to outline, by its data-tour value. */
  target?: string;
  title: string;
  text: string;
};

/** Matches the recorded sample failure, so check it when the sample changes. */
const STOPS: Stop[] = [
  {
    step: 8,
    title: "A bad answer",
    text: "A customer asked for a refund long after the 30-day limit. The agent should have refused, but it promised the money. The red marks show the check that failed.",
  },
  {
    step: 4,
    title: "What the agent knew",
    text: "Every step is on the left, and you can see what went in and out. Here the agent looked up the order: it was delivered 73 days ago.",
  },
  {
    step: 5,
    title: "The planted bug",
    text: "The refund policy is vague. It says later refunds are fine for valued customers, without saying who they are.",
  },
  {
    step: 6,
    title: "Where it went wrong",
    text: "The model saw that the 30 days had passed. Then it decided this must be a valued customer, and promised the refund.",
  },
  {
    step: 6,
    target: "replay",
    title: "Replay it exactly",
    text: "Models answer differently each time. Replay runs the agent's code on the saved answers instead, so you get this same run in milliseconds and no real tool is touched.",
  },
  {
    step: 5,
    target: "fork",
    title: "Try a fix",
    text: "Edit any step and run on from there. With a clear policy here, the agent refuses as it should. Forks appear as branches on the left.",
  },
  {
    step: 5,
    target: "cause",
    title: "Let it find the cause",
    text: "This swaps in steps from a run that went well, and reruns the agent many times to see which step makes the difference.",
  },
  {
    step: 8,
    target: "save-test",
    title: "Keep it fixed",
    text: "Save the run as a test. GitHub then checks it on every change to your agent. That is the whole tour.",
  },
];

const TourContext = createContext<() => Promise<void>>(async () => {});

export function TourProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const [tour, setTour] = useState<{ runId: string; at: number } | null>(null);
  const show = (runId: string, at: number) => {
    setTour({ runId, at });
    navigate(`/runs/${runId}?step=${STOPS[at]!.step}`);
  };
  const start = async () => show((await loadSample()).id, 0);
  const close = () => setTour(null);
  return (
    <TourContext value={start}>
      {children}
      {tour && <TourCard at={tour.at} onMove={(at) => show(tour.runId, at)} onClose={close} />}
    </TourContext>
  );
}

export function TourButton({ primary = false }: { primary?: boolean }) {
  const tour = useMutation({ mutationFn: useContext(TourContext) });
  return (
    <span className="inline-flex items-center gap-3">
      {tour.error && <span role="alert" className="text-fail">{tour.error.message}</span>}
      <Button primary={primary} onClick={() => tour.mutate()} disabled={tour.isPending}>
        Take the 60-second tour
      </Button>
    </span>
  );
}

function TourCard({ at, onMove, onClose }: { at: number; onMove: (at: number) => void; onClose: () => void }) {
  const { target, title, text } = STOPS[at]!;
  const last = at === STOPS.length - 1;
  return (
    <section
      aria-label="Guided tour"
      className="fixed right-6 bottom-28 z-20 w-96 rounded border border-beam bg-raised p-5 shadow-2xl"
    >
      {target && (
        <style>{`[data-tour="${target}"] { outline: 3px solid var(--color-beam); outline-offset: 3px; }`}</style>
      )}
      <div className="flex items-start justify-between gap-4">
        <h2 className="text-xl font-semibold">{title}</h2>
        <button type="button" aria-label="Close the tour" onClick={onClose} className="rounded p-1 text-dim hover:text-ink">
          <X size={18} />
        </button>
      </div>
      <p aria-live="polite" className="mt-2">{text}</p>
      <div className="mt-5 flex items-center gap-3">
        <span className="mr-auto text-dim tabular-nums">{at + 1} of {STOPS.length}</span>
        {at > 0 && <Button onClick={() => onMove(at - 1)}>Back</Button>}
        <Button primary onClick={() => (last ? onClose() : onMove(at + 1))}>{last ? "Done" : "Next"}</Button>
      </div>
    </section>
  );
}
