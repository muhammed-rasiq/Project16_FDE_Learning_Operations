import { redirect } from "next/navigation";
import { signIn } from "../actions";
import { currentSession } from "../lib/api";
import { Feedback } from "../lib/ui";

export const dynamic = "force-dynamic";

export default async function SignInPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  if (await currentSession()) redirect("/workspace");
  const search = await searchParams;
  return <main>
    <h1>Sign in</h1>
    <p className="intro">Local synthetic sign-in. A real company login is not part of this phase.</p>
    <Feedback search={search} />
    <section aria-labelledby="sign-in-form">
      <h2 id="sign-in-form">Synthetic identity</h2>
      <form action={signIn} className="stack">
        <label htmlFor="subject">Person (synthetic subject)</label>
        <input id="subject" name="subject" required maxLength={128} autoComplete="off" placeholder="for example l1" />
        <label htmlFor="org_key">Organization key</label>
        <input id="org_key" name="org_key" required maxLength={63} autoComplete="off" placeholder="for example alpha" />
        <button type="submit">Sign in</button>
      </form>
      <p className="hint">S1 fixture people: a1, f1, m1, l1, l2, l3 in <code>alpha</code>; b1, bl1 in <code>beta</code>.</p>
    </section>
  </main>;
}
