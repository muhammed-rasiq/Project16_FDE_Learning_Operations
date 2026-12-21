import Link from "next/link";
import { requireSession } from "../lib/api";
import { label } from "../lib/ui";

export const dynamic = "force-dynamic";

export default async function WorkspacePage() {
  const session = await requireSession();
  const circleName = new Map(session.circles.map(c => [c.id, c.name]));
  return <main>
    <h1>My workspace</h1>
    <p className="intro">{session.principal.display_name} in {session.organization.name}.</p>
    <section aria-labelledby="my-circles">
      <h2 id="my-circles">My circles</h2>
      {session.circles.length ? <ul>{session.circles.map(c =>
        <li key={c.id}><Link href={`/circles/${c.id}`}>{c.name}</Link> · {label(c.role)}</li>)}</ul>
        : <p>You are not in a circle yet.</p>}
    </section>
    <section aria-labelledby="share-start">
      <h2 id="share-start">Share with your circle</h2>
      <p><Link href="/learning">Go to your Learning Circle</Link> to share a discovery, an early win or a question,
        or see <Link href="/learning/mine">your updates</Link>.</p>
    </section>
    <section aria-labelledby="my-roles">
      <h2 id="my-roles">My roles</h2>
      {session.roles.length ? <ul>{session.roles.map(r =>
        <li key={`${r.role}-${r.scope_id}`}>{label(r.role)}
          {r.scope_type === "circle" ? <> · {circleName.get(r.scope_id) ?? "circle"}</> : null}
          {r.scope_type === "organization" ? <> · whole organization</> : null}
          {r.scope_type === "project" ? <> · <Link href="/projects">project</Link></> : null}</li>)}</ul>
        : <p>No facilitator, mentor, owner or administrator roles.</p>}
    </section>
    <section aria-labelledby="my-projects">
      <h2 id="my-projects">Projects</h2>
      <p>Project access is granted separately from circles. <Link href="/projects">See the projects available to you</Link>.</p>
    </section>
  </main>;
}
