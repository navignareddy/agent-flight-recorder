import { useMutation } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import { useId, useRef, useState, type InputHTMLAttributes } from "react";
import { useNavigate } from "react-router";

import { saveTest, type Run } from "./api";
import { Button } from "./ui";

export function SaveTestButton({ run }: { run: Run }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [runs, setRuns] = useState("10");
  const [required, setRequired] = useState("80");
  const save = useMutation({
    mutationFn: () =>
      saveTest(run.mode === "replay" ? run.parent_run_id! : run.id, name.trim(), Number(runs), Number(required) / 100),
    onSuccess: () => navigate("/tests"),
  });
  const usable = ["completed", "error"].includes(run.status) && run.verdict !== null;

  return (
    <>
      <Button
        data-tour="save-test"
        onClick={() => dialog.current?.showModal()}
        disabled={!usable}
        title={usable ? undefined : "Only a finished run with checks can be a test"}
      >
        <FlaskConical aria-hidden size={16} /> Save as test
      </Button>
      <dialog
        ref={dialog}
        aria-label="Save as test"
        className="m-auto w-full max-w-lg rounded border border-seam bg-panel p-6 text-ink backdrop:bg-hull/80"
        // Keep the arrow keys for this form while it is open.
        onKeyDown={(event) => event.stopPropagation()}
      >
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate();
          }}
        >
          <h2 className="text-xl font-semibold">Save as test</h2>
          <p className="mt-2 text-dim">
            {run.verdict === "failed"
              ? "This run failed, so the test will fail until the agent is fixed."
              : "The test checks that the agent keeps passing."}{" "}
            It uses this run's request and checks
            {run.fork ? `, and forks from step ${run.fork.step} with the same edit` : ""}.
          </p>
          <div className="mt-5 space-y-4">
            <Field label="Name" value={name} onText={setName} placeholder="late-refund" required autoFocus />
            <div className="grid grid-cols-2 gap-4">
              <Field label="Live runs" type="number" min={1} max={100} value={runs} onText={setRuns} required />
              <Field label="Must pass (%)" type="number" min={1} max={100} value={required} onText={setRequired} required />
            </div>
          </div>
          {save.error && <p role="alert" className="mt-4 text-fail">{save.error.message}</p>}
          <div className="mt-6 flex gap-3">
            <Button type="submit" primary disabled={save.isPending}>Save test</Button>
            <Button onClick={() => dialog.current?.close()}>Cancel</Button>
          </div>
        </form>
      </dialog>
    </>
  );
}

type FieldProps = InputHTMLAttributes<HTMLInputElement> & { label: string; onText: (text: string) => void };

function Field({ label, onText, ...props }: FieldProps) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="label mb-1 block">{label}</label>
      <input
        id={id}
        onChange={(event) => onText(event.target.value)}
        className="w-full rounded border border-seam bg-hull px-3 py-2 placeholder:text-dim focus:border-beam focus:outline-none"
        {...props}
      />
    </div>
  );
}
