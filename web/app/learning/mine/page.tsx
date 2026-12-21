// My updates: everything I have written, including drafts, private reflections and withdrawn updates.
import Link from "next/link";
import { api, requireSession } from "../../lib/api";
import { Denied } from "../../lib/ui";
import { day, Tags, type CheckinView } from "../shared";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;
const STATUS: Record<string, string> = { draft: "Draft", submitted: "Shared", corrected: "Shared, updated",
                                         withdrawn: "Withdrawn" };

export default async function MyUpdates({ searchParams }: { searchParams: Promise<Search> }) {
  await requireSession();
  const search = await searchParams;
  const cursor = typeof search.cursor === "string" ? search.cursor : "";
  const mine = await api<{ items: CheckinView[]; next_cursor: string | null }>(
    `/api/v1/check-ins/mine?limit=20${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`);
  if (!mine.data) return <main><h1>My updates</h1><Denied error={mine.error} /></main>;
  return <main>
    <p><Link href="/learning">← Your Learning Circle</Link></p>
    <h1>My updates</h1>
    <p className="intro">Only you see this list. Drafts and private reflections stay here until you share them.</p>
    <section aria-labelledby="list">
      <h2 id="list" className="sr-only">Updates</h2>
      {mine.data.items.length ? <ul className="cards">{mine.data.items.map(k => <li key={k.id} className="card">
        <p className="card-head"><span className={`badge ${k.status}`}>{STATUS[k.status ?? ""] ?? k.status}</span>
          {k.current.visibility === "private" ? <span className="badge private">Only you</span> : null}
          <span className="hint"> {k.circle.name} · {day(k.window_key)}</span></p>
        <Tags intent={k.current.intent} project={k.project} late={k.current.late} />
        {k.project_hidden ? <p className="hint">About a project you no longer have access to.</p> : null}
        <p className="summary">{k.current.summary}</p>
        <p><Link href={`/learning/updates/${k.id}`}>{k.status === "withdrawn" ? "View history" : "Open, add detail or withdraw"}</Link></p>
      </li>)}</ul> : <p>You have not written an update yet. <Link href="/learning">Share something</Link> when you are ready.</p>}
      {mine.data.next_cursor ? <p><Link href={`/learning/mine?cursor=${encodeURIComponent(mine.data.next_cursor)}`}>Older updates</Link></p> : null}
      {cursor ? <p><Link href="/learning/mine">Back to the newest</Link></p> : null}
    </section>
  </main>;
}
