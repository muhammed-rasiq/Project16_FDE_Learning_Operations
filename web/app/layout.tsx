import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import { signOut } from "./actions";
import { can, currentSession } from "./lib/api";
import "./styles.css";

export const metadata: Metadata = { title: "FDE Learning Operations", description: "Local synthetic workspace" };

export default async function Layout({ children }: { children: ReactNode }) {
  const session = await currentSession();
  return <html lang="en"><body>
    <a className="skip" href="#content">Skip to content</a>
    <header>
      <strong>FDE Learning Operations</strong>
      <span>{session ? `${session.principal.display_name} · ${session.organization.name}` : "Local synthetic"}</span>
      <nav aria-label="Primary">
        <ul>
          <li><Link href="/">Overview</Link></li>
          {session ? <>
            <li><Link href="/workspace">My workspace</Link></li>
            <li><Link href="/learning">Learning Circle</Link></li>
            <li><Link href="/learning/mine">My updates</Link></li>
            <li><Link href="/sessions">Sessions</Link></li>
            <li><Link href="/circles">Circles</Link></li>
            <li><Link href="/projects">Projects</Link></li>
            {can(session, "members.manage") ? <li><Link href="/admin/members">Members</Link></li> : null}
            {can(session, "audit.read") ? <li><Link href="/audit">Audit</Link></li> : null}
            <li><form action={signOut}><button type="submit" className="link">Sign out</button></form></li>
          </> : <li><Link href="/sign-in">Sign in</Link></li>}
        </ul>
      </nav>
    </header>
    <div id="content">{children}</div>
  </body></html>;
}
