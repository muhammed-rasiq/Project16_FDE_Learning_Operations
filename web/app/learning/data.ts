// Server-side data helpers for Learning Circle screens.
import { api, type Capabilities } from "../lib/api";
import type { Participation, ProjectRef } from "./shared";

type CircleList = { items: { id: string; name: string }[] };
type ProjectList = { items: (ProjectRef & { my_access: string; classification: string })[] };

/** Circles the person takes part in: member rows plus facilitator and mentor roles.
 *  Organization administration alone is not participation, so it adds nothing here. */
export async function participation(session: Capabilities): Promise<Participation[]> {
  const found = new Map<string, Participation>();
  for (const c of session.circles) found.set(c.id, { id: c.id, name: c.name, role: c.role });
  const leads = session.roles.filter(r => r.scope_type === "circle" && (r.role === "facilitator" || r.role === "mentor"));
  if (leads.length) {
    const names = new Map(((await api<CircleList>("/api/v1/circles")).data?.items ?? []).map(c => [c.id, c.name]));
    for (const r of leads) if (!found.has(r.scope_id) && names.has(r.scope_id)) {
      found.set(r.scope_id, { id: r.scope_id, name: names.get(r.scope_id)!, role: r.role });
    }
  }
  return [...found.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** Projects the person may write updates about (contribute or manage rights). */
export async function contributableProjects(): Promise<(ProjectRef & { classification: string })[]> {
  const list = (await api<ProjectList>("/api/v1/project-references")).data?.items ?? [];
  return list.filter(p => p.my_access === "contribute" || p.my_access === "manage")
    .map(({ id, external_key, title, classification }) => ({ id, external_key, title, classification }));
}
