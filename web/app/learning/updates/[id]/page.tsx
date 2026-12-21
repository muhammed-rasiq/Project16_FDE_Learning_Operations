// One update: its current content and the history the viewer may see. The author can add detail,
// share a draft or withdraw; other people only read (no peer-help actions until P04).
import Link from "next/link";
import { api, requireSession } from "../../../lib/api";
import { Denied, Feedback, newKey } from "../../../lib/ui";
import { ReviseForm, WithdrawForm } from "../../forms";
import { day, Links, moment, Tags, type CheckinView, type HistoryItem } from "../../shared";

export const dynamic = "force-dynamic";

type Search = Record<string, string | string[] | undefined>;
type History = { checkin: CheckinView; items: HistoryItem[]; next_cursor: string | null };

export default async function UpdatePage({ params, searchParams }: {
  params: Promise<{ id: string }>; searchParams: Promise<Search>;
}) {
  await requireSession();
  const { id } = await params;
  const search = await searchParams;
  const cursor = typeof search.cursor === "string" ? search.cursor : "";
  const result = await api<History>(`/api/v1/check-ins/${encodeURIComponent(id)}/history?limit=20` +
                                    (cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""));
  if (!result.data) return <main><h1>Update</h1><Denied error={result.error} /></main>;
  const { checkin: k, items, next_cursor } = result.data;
  const tz = k.circle.timezone;
  const mine = k.author.is_you;
  const withdrawn = k.status === "withdrawn";
  return <main>
    <p><Link href={mine ? "/learning/mine" : `/learning/pulse?circle=${k.circle.id}`}>
      ← {mine ? "My updates" : `Pulse · ${k.circle.name}`}</Link></p>
    <h1>{mine ? "Your update" : `Update from ${k.author.display_name}`}</h1>
    <p className="intro">{k.circle.name} · {day(k.window_key)}</p>
    <Feedback search={search} />
    {withdrawn ? <p className="notice" role="status">You withdrew this update on {moment(k.withdrawn_at, tz)}.
      It is hidden from everyone else; its history stays here for you.</p> : null}
    {k.status === "draft" ? <p className="notice" role="status">Draft. Only you can see it until you share it.</p> : null}
    {mine && !withdrawn && k.current.visibility === "private" ?
      <p className="notice" role="status">Private reflection. Only you can see it, and it is not counted anywhere.</p> : null}
    {k.project_hidden ? <p className="notice" role="status">You no longer have access to the project this update was about,
      so its name and links are hidden. You can still withdraw it.</p> : null}
    <section aria-labelledby="current">
      <h2 id="current">Current version</h2>
      <Tags intent={k.current.intent} project={k.project} late={k.current.late} />
      <p className="summary">{k.current.summary}</p>
      {k.current.detail ? <p className="detail">{k.current.detail}</p> : null}
      <Links links={k.current.evidence_links} />
      {mine && k.audience && !withdrawn ? <p className="audience"><strong>Who can see this:</strong> {k.audience.description}</p> : null}
    </section>
    {mine && !withdrawn && !k.project_hidden ? <section aria-labelledby="edit">
      <h2 id="edit">{k.status === "draft" ? "Finish and share" : "Add detail or correct"}</h2>
      <ReviseForm key={k.id} checkin={k} initialKey={newKey()} />
    </section> : null}
    <section aria-labelledby="history">
      <h2 id="history">History</h2>
      {items.length ? <ol className="history">{items.map((r, n) => <li key={r.revised_at ?? `${n}-${r.submitted_at}`}>
        <p className="hint">{mine && r.revision ? `Version ${r.revision} · ` : ""}
          {moment(r.revised_at ?? r.submitted_at, tz)}
          {mine && r.visibility === "private" ? " · only you" : ""}
          {mine && !r.submitted_at ? " · draft" : ""}{r.late ? " · added after its day" : ""}</p>
        <p className="summary">{r.summary}</p>
        {r.detail ? <p className="detail">{r.detail}</p> : null}
        <Links links={r.evidence_links} />
      </li>)}</ol> : <p>No earlier versions.</p>}
      {next_cursor ? <p><Link href={`/learning/updates/${k.id}?cursor=${encodeURIComponent(next_cursor)}`}>Later versions</Link></p> : null}
    </section>
    {mine && !withdrawn ? <section aria-labelledby="withdraw">
      <h2 id="withdraw">Withdraw</h2>
      <details><summary>Withdraw this update</summary>
        <WithdrawForm key={`${k.id}-withdraw`} checkin={k} initialKey={newKey()} />
      </details>
    </section> : null}
  </main>;
}
