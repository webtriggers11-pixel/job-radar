"use client";

import { use, useEffect, useState, type ReactNode } from "react";
import { browser } from "react-dom";
import { useRouter } from "next/navigation";
import { api, setCsrf } from "@/lib/api";
import Nav from "./Nav";
import { PageSkeleton } from "./Skeleton";
import { ToastProvider } from "./Toast";

// Every dashboard page renders inside this. It asks the API whether the session
// cookie is valid and sends the user to /login if not. The API checks again on
// every call, so this is only for a friendly redirect.
export default function AuthGate({ children }: { children: ReactNode }) {
  use(browser("The session check runs in the browser."));
  const [ready, setReady] = useState(false);
  const router = useRouter();

  useEffect(() => {
    api
      .get<{ authenticated: boolean; csrf?: string }>("/api/session")
      .then((session) => {
        if (!session.authenticated) {
          router.replace("/login");
          return;
        }
        setCsrf(session.csrf ?? null);
        setReady(true);
      })
      .catch(() => router.replace("/login"));
  }, [router]);

  if (!ready)
    return (
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">
        <PageSkeleton />
      </main>
    );
  return (
    <ToastProvider>
      <Nav />
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">{children}</main>
    </ToastProvider>
  );
}
