import Link from "next/link";
import { inviteMember } from "../../actions";
import { api, requireSession } from "../../lib/api";
import { Denied, Feedback, label, newKey } from "../../lib/ui";

export const dynamic = "force-dynamic";

type Member = { id: string; display_name: string; subject: string; status: string; version: number };

export default async function MembersPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  await requireSession();
  const search = await searchParams;
  const members = await api<{ items: Member[] }>("/api/v1/admin/memberships");
  if (!members.data) return <main><h1>Members</h1><Denied error={members.error} /></main>;
  return <main>
    <h1>Members</h1>
    <p className="intro">Organization members and their grants. Coaching information is never shown here.</p>
    <Feedback search={search} />
    <section aria-labelledby="invite">
      <h2 id="invite">Invite a member</h2>
      <form action={inviteMember} className="stack narrow">
        <input type="hidden" name="idempotency_key" value={newKey()} />
        <label htmlFor="subject">Synthetic subject</label>
        <input id="subject" name="subject" required pattern="[a-z0-9][a-z0-9._-]{0,127}" autoComplete="off" />
        <label htmlFor="display_name">Display name</label>
        <input id="display_name" name="display_name" required maxLength={120} autoComplete="off" />
        <button type="submit">Send invitation</button>
      </form>
    </section>
    <section aria-labelledby="member-list">
      <h2 id="member-list">All members ({members.data.items.length})</h2>
      <div className="table-wrap"><table>
        <caption className="sr-only">Members of this organization</caption>
        <thead><tr><th scope="col">Name</th><th scope="col">Subject</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead>
        <tbody>{members.data.items.map(m => <tr key={m.id}>
          <th scope="row">{m.display_name}</th><td><code>{m.subject}</code></td>
          <td><span className={`badge ${m.status}`}>{label(m.status)}</span></td>
          <td><Link href={`/admin/members/${m.id}`} aria-label={`Manage ${m.display_name}`}>Manage</Link></td>
        </tr>)}</tbody>
      </table></div>
    </section>
  </main>;
}
