import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./styles.css";

export const metadata: Metadata = { title: "FDE Learning Operations", description: "Local synthetic Phase 0 workspace" };

export default function Layout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>
    <header><strong>FDE Learning Operations</strong><span>Phase 0 · Local synthetic</span></header>
    {children}
  </body></html>;
}
