"use client";

import { useId, type ReactNode } from "react";

// Explains a score or label on hover, on keyboard focus, and on tap (phones).
export default function Tip({ text, children, align = "left" }: { text: string; children: ReactNode; align?: "left" | "right" }) {
  const id = useId();
  return (
    <span className="group relative inline-flex">
      <span tabIndex={0} aria-describedby={id} className="inline-flex cursor-help">
        {children}
      </span>
      <span
        id={id}
        role="tooltip"
        className={`absolute bottom-full z-40 mb-2 hidden w-64 max-w-[80vw] rounded-md bg-zinc-900 px-3 py-2 text-left text-[13px] font-normal leading-snug text-white shadow-lg group-focus-within:block group-hover:block dark:bg-zinc-100 dark:text-zinc-900 ${align === "right" ? "right-0" : "left-0"}`}
      >
        {text}
      </span>
    </span>
  );
}
