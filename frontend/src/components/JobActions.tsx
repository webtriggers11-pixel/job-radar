"use client";

import { useState } from "react";
import { act, notifyJobsChanged, pasteDescription, type Job, type JobDetail } from "@/lib/api";
import { SKIP_REASONS } from "./Actions";
import Confirm from "./Confirm";
import { useToast } from "./Toast";

const MIN_PASTE = 200;
// The paste endpoint accepts these statuses (routes.py).
const PASTE_STATUSES = ["scored", "sent", "saved", "skipped"];

// Buttons for the later stages; each one has Undo like the rest.
const MORE: [string, string, string][] = [
  ["restore", "Restore", "Restored to New"],
  ["hr_call", "HR call", "Moved to HR call"],
  ["interview", "Interview", "Moved to Interview"],
  ["offer", "Offer", "Moved to Offer"],
  ["rejected", "Rejected", "Marked as rejected"],
  ["no_response", "No response", "Moved to No response"],
];

type Props = {
  job: Job;
  // "status": the job changed status (a list may drop it); "paste": it was scored again.
  onDone: (job: JobDetail, kind: "status" | "paste") => void;
  more?: boolean;
};

export default function JobActions({ job, onDone, more = false }: Props) {
  const [confirm, setConfirm] = useState(false);
  const [mode, setMode] = useState<"none" | "paste" | "skip">("none");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [warning, setWarning] = useState<string | null>(null);
  const toast = useToast();
  const can = (action: string) => job.actions.includes(action);
  const canPaste = job.description_level !== "full" && PASTE_STATUSES.includes(job.status);

  async function change(action: string, done: string, reason?: string) {
    setBusy(true);
    try {
      const result = await act(job.id, action, reason ? { reason } : {});
      notifyJobsChanged();
      onDone(result.job, "status");
      toast(done, {
        undo: async () => {
          try {
            const back = await act(job.id, "undo");
            notifyJobsChanged();
            onDone(back.job, "status");
            toast("Undone");
          } catch (e) {
            toast(e instanceof Error ? e.message : "Could not undo", { tone: "error" });
          }
        },
      });
    } catch (e) {
      toast(e instanceof Error ? e.message : "Something went wrong", { tone: "error" });
    } finally {
      setBusy(false);
      setMode("none");
    }
  }

  async function paste() {
    setBusy(true);
    setWarning(null);
    try {
      const result = await pasteDescription(job.id, text);
      setWarning(result.warning);
      setMode("none");
      setText("");
      onDone(result.job, "paste");
      toast(result.notice);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Scoring failed", { tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      {warning && <p className="chip chip-amber">Warning: {warning}</p>}
      <p className="muted">
        How to apply: <span className="font-medium text-zinc-800 dark:text-zinc-100">{job.apply_route}</span>
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <a href={job.url} target="_blank" rel="noopener noreferrer" className="btn-primary">
          Open & apply ↗
        </a>
        {can("applied") && (
          <button className="btn" disabled={busy} onClick={() => setConfirm(true)}>
            Mark applied
          </button>
        )}
        {canPaste && (
          <button className="btn" disabled={busy} aria-expanded={mode === "paste"} onClick={() => setMode(mode === "paste" ? "none" : "paste")}>
            Paste description
          </button>
        )}
        {can("skip") && (
          <button className="btn" disabled={busy} aria-expanded={mode === "skip"} onClick={() => setMode(mode === "skip" ? "none" : "skip")}>
            Skip
          </button>
        )}
        {can("save") && (
          <button className="btn" disabled={busy} onClick={() => change("save", "Saved for later")}>
            Save
          </button>
        )}
        {more &&
          MORE.filter(([action]) => can(action)).map(([action, label, done]) => (
            <button key={action} className="btn" disabled={busy} onClick={() => change(action, done)}>
              {label}
            </button>
          ))}
      </div>

      {mode === "skip" && (
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Why skip?">
          <span className="text-sm font-medium">Why skip?</span>
          {SKIP_REASONS.map(([code, label]) => (
            <button key={code} className="btn" disabled={busy} onClick={() => change("skip", `Skipped: ${label.toLowerCase()}`, code)}>
              {label}
            </button>
          ))}
        </div>
      )}

      {mode === "paste" && (
        <div className="space-y-2">
          <label htmlFor={`paste-${job.id}`} className="text-sm font-medium">
            Paste the full job description. It is scored again as a full description.
          </label>
          <textarea id={`paste-${job.id}`} className="input min-h-40" value={text} onChange={(e) => setText(e.target.value)} />
          <div className="flex items-center gap-3">
            <button className="btn-primary" disabled={busy || text.trim().length < MIN_PASTE} onClick={paste}>
              {busy ? "Scoring… up to a minute" : "Score again"}
            </button>
            <span className="muted">{text.trim().length < MIN_PASTE ? `At least ${MIN_PASTE} characters` : "Ready"}</span>
          </div>
        </div>
      )}

      {confirm && (
        <Confirm
          title="Mark as applied?"
          confirmLabel="Yes, I applied"
          onCancel={() => setConfirm(false)}
          onConfirm={() => {
            setConfirm(false);
            change("applied", "Marked as applied. It is in the Tracker now.");
          }}
        >
          Did you finish the application for <strong>{job.title}</strong> at <strong>{job.company}</strong>?
        </Confirm>
      )}
    </div>
  );
}
