import Link from "next/link";
import { updateMembership } from "../../../actions";
import { api, requireSession } from "../../../lib/api";
import { Denied, Feedback, label, newKey } from "../../../lib/ui";

export const dynamic = "force-dynamic";

type Detail = {
  id: string; display_name: string; subject: string; status: string; version: number;
  role_grants: { id: string; role: string; scope_type: string; scope_label: string | null; valid_from: string }[];
  circles: { id: string; key: string; name: string; role: string }[];
  project_grants: { project_ref_id: string; external_key: string; title: string; rights: string }[];
};
type Circle = { id: string; key: string; name: string };
type Project = { id: string; external_key: string; title: string };

const NEXT_STATUS: Record<string, string[]> = {
  invited: ["active", "removed"], active: ["suspended", "removed"], suspended: ["active", "removed"], removed: [],
};

export default async function MemberPage({ params, searchParams }: {
  params: Promise<{ id: string }>; searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const session = await requireSession();
  const { id } = await params;
  const search = await searchParams;
  const result = await api<Detail>(`/api/v1/admin/memberships/${encodeURIComponent(id)}`);
  if (!result.data) return <main><h1>Member</h1><Denied error={result.error} /></main>;
  const m = result.data;
  const [circles, projects] = await Promise.all([
    api<{ items: Circle[] }>("/api/v1/circles"), api<{ items: Project[] }>("/api/v1/project-references"),
  ]);
  const hidden = (extra?: Record<string, string>) => <>
    <input type="hidden" name="membership_id" value={m.id} />
    <input type="hidden" name="version" value={m.version} />
    <input type="hidden" name="idempotency_key" value={newKey()} />
    {Object.entries(extra ?? {}).map(([k, v]) => <input key={k} type="hidden" name={k} value={v} />)}
  </>;
  return <main>
    <p><Link href="/admin/members">← Members</Link></p>
    <h1>{m.display_name}</h1>
    <p className="intro"><code>{m.subject}</code> · <span className={`badge ${m.status}`}>{label(m.status)}</span> · version {m.version}</p>
    <Feedback search={search} />

    <section aria-labelledby="status">
      <h2 id="status">Membership status</h2>
      {NEXT_STATUS[m.status].length ? <form action={updateMembership} className="inline">
        {hidden()}
        <label htmlFor="status-select">Change to</label>
        <select id="status-select" name="status" required>
          {NEXT_STATUS[m.status].map(s => <option key={s} value={s}>{label(s)}</option>)}
        </select>
        <button type="submit">Update status</button>
      </form> : <p>This membership has ended. Its history is kept.</p>}
    </section>

    <section aria-labelledby="roles">
      <h2 id="roles">Role grants</h2>
      {m.role_grants.length ? <ul className="rows">{m.role_grants.map(g => <li key={g.id}>
        <span>{label(g.role)} · {g.scope_type === "organization" ? "whole organization" : g.scope_label}</span>
        <form action={updateMembership}>{hidden({ revoke_grant_id: g.id })}
          <button type="submit" className="secondary" aria-label={`Revoke ${label(g.role)} ${g.scope_label ?? ""}`}>Revoke</button>
        </form>
      </li>)}</ul> : <p>No role grants.</p>}
      {m.status === "active" ? <form action={updateMembership} className="inline">
        {hidden()}
        <label htmlFor="add-grant">Add role</label>
        <select id="add-grant" name="add_grant" required>
          <option value={`org_admin|${session.organization.id}`}>Organization administrator</option>
          {(circles.data?.items ?? []).flatMap(c => [
            <option key={`f-${c.id}`} value={`facilitator|${c.id}`}>Facilitator · {c.name}</option>,
            <option key={`m-${c.id}`} value={`mentor|${c.id}`}>Mentor · {c.name}</option>])}
          {(projects.data?.items ?? []).map(p =>
            <option key={p.id} value={`project_owner|${p.id}`}>Project owner · {p.external_key} {p.title}</option>)}
        </select>
        <button type="submit">Grant role</button>
      </form> : null}
    </section>

    <section aria-labelledby="circles">
      <h2 id="circles">Circles</h2>
      {m.circles.length ? <ul>{m.circles.map(c => <li key={c.id}><Link href={`/circles/${c.id}`}>{c.name}</Link> · {label(c.role)}</li>)}</ul>
        : <p>Not in any circle.</p>}
    </section>

    <section aria-labelledby="projects">
      <h2 id="projects">Project access</h2>
      <p className="hint">Granted per project on the <Link href="/projects">Projects</Link> screen, independently of circles.</p>
      {m.project_grants.length ? <ul>{m.project_grants.map(p =>
        <li key={p.project_ref_id}>{p.external_key} · {p.title} · {label(p.rights)}</li>)}</ul> : <p>No project access.</p>}
    </section>
  </main>;
}
