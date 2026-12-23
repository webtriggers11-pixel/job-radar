"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { api, setCsrf } from "@/lib/api";

const LINKS = [
  ["/", "Today"],
  ["/tracker", "Tracker"],
  ["/jobs", "All jobs"],
  ["/rejected", "Rejected"],
  ["/settings", "Profile & filters"],
  ["/status", "Status"],
] as const;

export default function Nav() {
  const path = usePathname();
  const router = useRouter();

  async function logout() {
    await api.post("/api/logout").catch(() => undefined);
    setCsrf(null);
    router.replace("/login");
  }

  return (
    <header className="border-b border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-950">
      <nav className="mx-auto flex max-w-5xl flex-wrap items-center gap-1 px-4 py-2 text-sm">
        <span className="mr-3 font-semibold">Job Assistant</span>
        {LINKS.map(([href, label]) => {
          const active = href === "/" ? path === "/" : path.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              className={`rounded px-2 py-1 ${active ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900" : "hover:bg-zinc-100 dark:hover:bg-zinc-800"}`}
            >
              {label}
            </Link>
          );
        })}
        <button onClick={logout} className="ml-auto rounded px-2 py-1 text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800">
          Log out
        </button>
      </nav>
    </header>
  );
}
