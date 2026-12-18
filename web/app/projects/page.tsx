import { createProjectReference, saveProjectGrants } from "../actions";
import { api, can, requireSession } from "../lib/api";
import { Denied, Feedback, label, newKey } from "../lib/ui";

export const dynamic = "force-dynamic";

type Ref = {
  id: string; source_kind: string; external_key: string; title: string; classification: string; my_access: string;
  version?: number; grants?: { membership_id: string; display_name: string; rights: string }[];
};
type Member = { id: string; display_name: string };

export default async function ProjectsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const session = await requireSession();
  const search = await searchParams;
  const refs = await api<{ items: Ref[] }>("/api/v1/project-references");
  if (!refs.data) return <main><h1>Projects</h1><Denied error={refs.error} /></main>;
  const manages = refs.data.items.some(r => r.my_access === "manage");
  const members = manages ? await api<{ items: Member[] }>("/api/v1/admin/memberships?status=active") : null;
  return <main>
    <h1>Project references</h1>
    <p className="intro">{can(session, "projects.manage")
      ? "The organization's project registry. Access is granted per person, independently of circles."
      : "Only the project references you have been granted are listed here."}</p>
    <Feedback search={search} />
    <section aria-labelledby="registry">
      <h2 id="registry">{can(session, "projects.manage") ? "Registry" : "My project references"}</h2>
      {refs.data.items.length ? <div className="table-wrap"><table>
        <caption className="sr-only">Project references</caption>
        <thead><tr><th scope="col">Key</th><th scope="col">Title</th><th scope="col">Classification</th><th scope="col">My access</th></tr></thead>
        <tbody>{refs.data.items.map(r => <tr key={r.id}>
          <th scope="row"><code>{r.external_key}</code></th><td>{r.title}</td>
          <td><span className={`badge ${r.classification}`}>{label(r.classification)}</span></td><td>{label(r.my_access)}</td>
        </tr>)}</tbody>
      </table></div> : <p>No project references are available to you.</p>}
    </section>

    {refs.data.items.filter(r => r.my_access === "manage").map(r => <section key={r.id} aria-labelledby={`grants-${r.id}`}>
      <h2 id={`grants-${r.id}`}>Access to {r.external_key} · {r.title}</h2>
      <p className="hint">Version {r.version}. If someone else saves first, you will be asked to review the latest access.</p>
      {members?.data ? <form action={saveProjectGrants} className="grants">
        <input type="hidden" name="idempotency_key" value={newKey()} />
        <input type="hidden" name="ref_id" value={r.id} />
        <input type="hidden" name="version" value={r.version} />
        <input type="hidden" name="return_to" value="/projects" />
        <fieldset><legend className="sr-only">Access per member</legend>
          {members.data.items.map(m => {
            const current = r.grants?.find(g => g.membership_id === m.id)?.rights ?? "";
            const id = `rights-${r.id}-${m.id}`;
            return <div key={m.id} className="grant-row">
              <label htmlFor={id}>{m.display_name}</label>
              <select id={id} name={`rights:${m.id}`} defaultValue={current}>
                <option value="">No access</option><option value="view">View</option>
                <option value="contribute">Contribute</option><option value="manage">Manage</option>
              </select>
            </div>;
          })}
        </fieldset>
        <button type="submit">Save access</button>
      </form> : <p>Current access: {(r.grants ?? []).map(g => `${g.display_name} (${g.rights})`).join(", ") || "none"}.</p>}
    </section>)}

    {can(session, "projects.manage") ? <section aria-labelledby="new-ref">
      <h2 id="new-ref">Register a project reference</h2>
      <p className="hint">Reference only: project content is not imported in this phase.</p>
      <form action={createProjectReference} className="stack narrow">
        <input type="hidden" name="idempotency_key" value={newKey()} />
        <label htmlFor="external_key">External key</label>
        <input id="external_key" name="external_key" required pattern="[A-Za-z0-9][A-Za-z0-9._-]*" maxLength={64} />
        <label htmlFor="title">Title</label><input id="title" name="title" required maxLength={200} />
        <label htmlFor="classification">Classification</label>
        <select id="classification" name="classification" defaultValue="restricted">
          <option value="internal">Internal</option><option value="restricted">Restricted</option>
          <option value="confidential">Confidential</option></select>
        <button type="submit">Register</button>
      </form>
    </section> : null}
  </main>;
}
