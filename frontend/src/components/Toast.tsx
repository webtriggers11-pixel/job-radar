"use client";

import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";

// Short messages at the bottom of the screen. A status change comes with Undo for
// 10 seconds (UI.md 11: every status-changing action has Undo).
type Toast = { id: number; text: string; tone: "ok" | "warn" | "error"; undo?: () => Promise<void> };
type Show = (text: string, options?: { tone?: Toast["tone"]; undo?: () => Promise<void> }) => void;

const ToastContext = createContext<Show>(() => undefined);
const UNDO_MS = 10_000;

export function useToast(): Show {
  return useContext(ToastContext);
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);

  const dismiss = useCallback((id: number) => setToasts((all) => all.filter((t) => t.id !== id)), []);

  const show = useCallback<Show>(
    (text, options = {}) => {
      const id = next.current++;
      setToasts((all) => [...all.slice(-2), { id, text, tone: options.tone ?? "ok", undo: options.undo }]);
      setTimeout(() => dismiss(id), options.undo ? UNDO_MS : 6_000);
    },
    [dismiss],
  );

  async function undo(toast: Toast) {
    dismiss(toast.id);
    try {
      await toast.undo?.();
    } catch (e) {
      show(e instanceof Error ? e.message : "Could not undo", { tone: "error" });
    }
  }

  const tones = {
    ok: "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900",
    warn: "bg-amber-100 text-amber-950 border border-amber-300",
    error: "bg-red-100 text-red-950 border border-red-300",
  };

  return (
    <ToastContext.Provider value={show}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-4 z-50 flex flex-col items-center gap-2 px-4">
        {toasts.map((t) => (
          <div key={t.id} role="status" className={`pointer-events-auto flex max-w-md items-center gap-3 rounded-lg px-4 py-2 text-sm shadow-lg ${tones[t.tone]}`}>
            <span>{t.text}</span>
            {t.undo && (
              <button className="font-semibold underline underline-offset-2" onClick={() => undo(t)}>
                Undo
              </button>
            )}
            <button aria-label="Close" className="opacity-70 hover:opacity-100" onClick={() => dismiss(t.id)}>
              ✕
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
