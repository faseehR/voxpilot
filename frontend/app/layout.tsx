import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "VoxPilot — Real-time Voice Agent",
  description: "Sub-second voice AI for interviews, triage intake and sales qualification.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="font-sans antialiased">
        <header className="sticky top-0 z-20 border-b border-line/70 bg-ink/70 backdrop-blur">
          <nav className="mx-auto flex max-w-7xl items-center justify-between px-6 py-3.5">
            <Link href="/" className="flex items-center gap-2.5">
              <span className="relative flex h-7 w-7 items-center justify-center rounded-lg bg-accent">
                <span className="flex items-end gap-[2px]">
                  {[6, 11, 8, 13, 5].map((h, i) => (
                    <span key={i} className="w-[2px] rounded bg-ink" style={{ height: h }} />
                  ))}
                </span>
              </span>
              <span className="text-[15px] font-semibold tracking-tight">VoxPilot</span>
            </Link>
            <div className="flex items-center gap-1 text-sm">
              <Link href="/" className="rounded-lg px-3 py-1.5 text-mute hover:bg-white/5 hover:text-white">
                New call
              </Link>
              <Link href="/dashboard" className="rounded-lg px-3 py-1.5 text-mute hover:bg-white/5 hover:text-white">
                Dashboard
              </Link>
            </div>
          </nav>
        </header>
        <main className="mx-auto max-w-7xl px-6 py-8">{children}</main>
      </body>
    </html>
  );
}
