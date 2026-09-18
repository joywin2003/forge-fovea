import type { ReactNode } from "react";
import Sidebar from "./Sidebar";

export default function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="relative z-10 min-h-screen md:pl-56">
      <Sidebar />
      <main className="min-h-screen">{children}</main>
    </div>
  );
}
