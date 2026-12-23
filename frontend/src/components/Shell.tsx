import { Suspense, type ReactNode } from "react";
import AuthGate from "./AuthGate";

// Server wrapper: the logged-in part renders only in the browser.
export default function Shell({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<p className="p-6 text-sm text-zinc-500">Loading…</p>}>
      <AuthGate>{children}</AuthGate>
    </Suspense>
  );
}
