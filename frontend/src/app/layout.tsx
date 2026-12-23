import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Job Assistant",
  description: "Your daily jobs, tracker and filters.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col bg-zinc-50 text-zinc-900 dark:bg-zinc-900 dark:text-zinc-100">
        {children}
      </body>
    </html>
  );
}
