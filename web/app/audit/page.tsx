import Link from "next/link";
import { api, requireSession } from "../lib/api";
import { Denied, label } from "../lib/ui";

export const dynamic = "force-dynamic";

type Event = {
  id: string; action: string; target_type: string; result: string; actor: string | null;
  correlation_id: string; created_at: string; target_version: number | null;
};

export default async function AuditPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  await requireSession();
  const search = await searchParams;
  const before = typeof search.before === "string" ? `&before=${encodeURIComponent(search.before)}` : "";
  const audit = await api<{ items: Event[]; next_before: string | null }>(`/api/v1/audit?limit=50${before}`);
  if (!audit.data) return <main><h1>Audit</h1><Denied error={audit.error} /></main>;
  return <main>
    <h1>Audit</h1>
    <p className="intro">Every administrative change and refused attempt in this organization, newest first.</p>
    <section aria-labelledby="events">
      <h2 id="events">Events</h2>
      <div className="table-wrap"><table>
        <caption className="sr-only">Audit events</caption>
        <thead><tr><th scope="col">When (UTC)</th><th scope="col">Who</th><th scope="col">Action</th><th scope="col">Result</th><th scope="col">Correlation</th></tr></thead>
        <tbody>{audit.data.items.map(e => <tr key={e.id}>
          <td>{e.created_at.replace("T", " ").slice(0, 19)}</td><td>{e.actor ?? "system"}</td>
          <th scope="row">{label(e.action)}{e.target_version ? ` · v${e.target_version}` : ""}</th>
          <td><span className={`badge ${e.result}`}>{e.result}</span></td><td><code>{e.correlation_id.slice(0, 8)}</code></td>
        </tr>)}</tbody>
      </table></div>
      {audit.data.next_before ? <p><Link href={`/audit?before=${encodeURIComponent(audit.data.next_before)}`}>Older events</Link></p> : null}
    </section>
  </main>;
}
