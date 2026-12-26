"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, JOBS_CHANGED, setCsrf, type Goal } from "@/lib/api";
import ThemeToggle from "./ThemeToggle";

const LINKS = [
  ["/", "Today"],
  ["/tracker", "Tracker"],
  ["/jobs", "All jobs"],
  ["/rejected", "Not a match"],
  ["/settings", "Profile & filters"],
  ["/status", "Status"],
] as const;

function GoalWidget() {
  const [goal, setGoal] = useState<Goal | null>(null);
  useEffect(() => {
    const load = () =>
      api
        .get<{ goal: Goal }>("/api/stats")
        .then((s) => setGoal(s.goal))
        .catch(() => undefined);
    load();
    window.addEventListener(JOBS_CHANGED, load);
    return () => window.removeEventListener(JOBS_CHANGED, load);
  }, []);
  if (!goal) return null;
  const reached = goal.hr_calls >= goal.hr_call_goal;
  return (
    <p className="text-[13px] text-zinc-700 dark:text-zinc-200" title="Goal: 2 HR calls or shortlists from focused applications">
      <span className={reached ? "font-semibold text-green-800 dark:text-green-300" : "font-semibold"}>
        HR calls: {goal.hr_calls} / {goal.hr_call_goal}
      </span>
      <span aria-hidden> · </span>
      Applied this week: <span className="font-semibold">{goal.applied_this_week}</span>
    </p>
  );
}

export default function Nav() {
  const path = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);

  async function logout() {
    await api.post("/api/logout").catch(() => undefined);
    setCsrf(null);
    router.replace("/login");
  }

  const links = LINKS.map(([href, label]) => {
    // Exact match: a job page (/jobs/12) belongs to no single list.
    const active = path === href;
    return (
      <Link
        key={href}
        href={href}
        onClick={() => setOpen(false)}
        aria-current={active ? "page" : undefined}
        className={`rounded-md px-3 py-1.5 text-sm ${active ? "bg-blue-700 font-semibold text-white dark:bg-blue-500 dark:text-zinc-950" : "text-zinc-700 hover:bg-zinc-100 dark:text-zinc-200 dark:hover:bg-zinc-800"}`}
      >
        {label}
      </Link>
    );
  });

  return (
    <header className="sticky top-0 z-30 border-b border-zinc-200 bg-white/95 backdrop-blur dark:border-zinc-800 dark:bg-zinc-950/95">
      <div className="mx-auto flex max-w-6xl items-center gap-3 px-4 py-2">
        <Link href="/" className="shrink-0 font-bold">
          Job Assistant
        </Link>
        <nav className="hidden flex-1 flex-wrap gap-1 lg:flex" aria-label="Main">
          {links}
        </nav>
        <div className="ml-auto flex items-center gap-1">
          <div className="hidden sm:block">
            <GoalWidget />
          </div>
          <ThemeToggle />
          <button onClick={logout} className="btn-quiet hidden lg:inline-flex">
            Log out
          </button>
          <button className="btn-quiet lg:hidden" aria-expanded={open} aria-controls="menu" onClick={() => setOpen(!open)}>
            {open ? "✕ Close" : "☰ Menu"}
          </button>
        </div>
      </div>
      <div className="border-t border-zinc-100 px-4 py-1.5 sm:hidden dark:border-zinc-800">
        <GoalWidget />
      </div>
      {open && (
        <nav id="menu" className="flex flex-col gap-1 border-t border-zinc-200 px-4 py-2 lg:hidden dark:border-zinc-800" aria-label="Main">
          {links}
          <button onClick={logout} className="btn-quiet justify-start">
            Log out
          </button>
        </nav>
      )}
    </header>
  );
}
