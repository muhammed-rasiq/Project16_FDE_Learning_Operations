"use server";
// P03 form actions. One table maps each form ("op") to its API call and where to go next.
// `act` serves plain button forms: on failure it returns to the page with an error code only.
// `actKeep` serves forms with typed text (topic, notes, recap, addendum, cancel reason): on failure it
// returns the error to the form so the text stays where it was. Narrative text never goes in a URL.
// The API authorizes every call itself; these forms only carry ids and versions.
import { randomUUID } from "node:crypto";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { api, type ApiError } from "../lib/api";

export type KeepState = { key: string; error?: string; fields?: string[]; existing?: string; current?: number };

type Call = { path: string; method: "POST" | "PUT" | "PATCH"; body: Record<string, unknown>;
              next: (data: { id?: string }) => string };

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

const trimmed = (form: FormData, name: string) => text(form, name).trim();
const num = (form: FormData, name: string) => (trimmed(form, name) ? Number(trimmed(form, name)) : null);
const enc = encodeURIComponent;

function call(form: FormData): Call {
  const op = text(form, "op");
  const sid = enc(text(form, "session_id"));
  const toConsole = (notice: string, anchor = "agenda") => () => `/sessions/${sid}?notice=${notice}#${anchor}`;
  switch (op) {
    case "plan": {
      const body: Record<string, unknown> = { circle_id: text(form, "circle_id"), mode: text(form, "mode") || "hybrid",
        duration_minutes: num(form, "duration_minutes") ?? 60 };
      if (text(form, "when") === "specific") body.local_start = `${trimmed(form, "local_date")}T${trimmed(form, "local_time")}`;
      return { path: "/api/v1/sessions", method: "POST", body, next: d => `/sessions/${enc(d.id ?? "")}?notice=session_planned` };
    }
    case "transition": {
      const action = text(form, "action");
      const body: Record<string, unknown> = { action, expected_version: num(form, "expected_version") };
      if (action === "cancel") body.reason = text(form, "reason");
      return { path: `/api/v1/sessions/${sid}/transitions`, method: "POST", body,
               next: () => action === "publish" ? `/sessions/${sid}/brief?notice=session_published`
                 : `/sessions/${sid}?notice=session_${action}` };
    }
    case "add_update":
      return { path: `/api/v1/sessions/${sid}/agenda`, method: "POST",
               body: { source_checkin_id: text(form, "checkin_id"), early: text(form, "early") === "on" },
               next: toConsole("agenda_added") };
    case "add_topic":
      return { path: `/api/v1/sessions/${sid}/agenda`, method: "POST",
               body: { topic: text(form, "topic"), timebox_minutes: num(form, "timebox_minutes"),
                       early: text(form, "early") === "on" }, next: toConsole("agenda_added") };
    case "carry":
      return { path: `/api/v1/sessions/${sid}/agenda`, method: "POST",
               body: { carried_followup_id: text(form, "followup_id") }, next: toConsole("agenda_added") };
    case "move":
      return { path: `/api/v1/sessions/${sid}/agenda-order`, method: "PUT",
               body: { expected_version: num(form, "expected_version"), item_ids: text(form, "item_ids").split(",") },
               next: toConsole("agenda_moved", `item-${text(form, "item_id")}`) };
    case "item": {
      const body: Record<string, unknown> = { expected_version: num(form, "expected_version") };
      if (text(form, "status")) body.status = text(form, "status");
      if (text(form, "early")) body.early = text(form, "early") === "true";
      if (form.has("timebox_minutes")) body.timebox_minutes = num(form, "timebox_minutes");
      if (form.has("decision")) body.decision = text(form, "decision").trim() || null;
      return { path: `/api/v1/sessions/${sid}/agenda/${enc(text(form, "item_id"))}`, method: "PATCH", body,
               next: toConsole("item_saved", `item-${text(form, "item_id")}`) };
    }
    case "followup": {
      const body: Record<string, unknown> = { owner_principal_id: text(form, "owner_principal_id"),
        title: text(form, "title"), due_on: trimmed(form, "due_on") || null };
      if (text(form, "item_id")) {
        body.agenda_item_id = text(form, "item_id");
        body.decision = text(form, "decision").trim() || null;
        body.item_expected_version = num(form, "expected_version");
      }
      return { path: `/api/v1/sessions/${sid}/follow-ups`, method: "POST", body,
               next: toConsole("followup_added", text(form, "item_id") ? `item-${text(form, "item_id")}` : "followups") };
    }
    case "followup_state": {
      const back = text(form, "return_to").split("#")[0];
      return { path: `/api/v1/sessions/${sid}/follow-ups/${enc(text(form, "followup_id"))}`, method: "PATCH",
               body: { expected_version: num(form, "expected_version"), state: text(form, "state") },
               next: () => `${back.startsWith("/") && !back.startsWith("//") ? back : `/sessions/${sid}`}` +
                 "?notice=followup_updated#followups" };
    }
    case "recap": {
      const body: Record<string, unknown> = { content: text(form, "content"),
        visibility: text(form, "visibility") === "facilitators" ? "facilitators" : "circle",
        milestone_item_ids: form.getAll("milestone").filter((v): v is string => typeof v === "string") };
      if (text(form, "supersedes_id")) {
        body.supersedes_id = text(form, "supersedes_id");
        body.correction_reason = text(form, "correction_reason");
      }
      return { path: `/api/v1/sessions/${sid}/recaps`, method: "POST", body,
               next: () => `/sessions/${sid}/publish?notice=${body.supersedes_id ? "recap_corrected" : "recap_saved"}` };
    }
    case "addendum": {
      const body: Record<string, unknown> = { content: text(form, "content"),
        scope: text(form, "scope") === "facilitators" ? "facilitators" : "circle" };
      if (text(form, "source_checkin_id")) body.source_checkin_id = text(form, "source_checkin_id");
      return { path: `/api/v1/sessions/${sid}/addenda`, method: "POST", body,
               next: () => `/sessions/${sid}/brief?notice=addendum_added#addenda` };
    }
    case "cadence": {
      const cid = enc(text(form, "circle_id"));
      return { path: `/api/v1/circles/${cid}/cadence`, method: "PATCH",
               body: { expected_cadence_version: num(form, "expected_cadence_version"),
                       frequency: text(form, "frequency"), weekday: num(form, "weekday"),
                       local_time: trimmed(form, "local_time") },
               next: () => `/circles/${cid}?notice=cadence_saved#cadence` };
    }
    default:
      return { path: "/api/v1/unknown", method: "POST", body: {}, next: () => "/sessions" };
  }
}

type Failure = ApiError & { session_id?: string };

async function run(form: FormData, key: string) {
  const c = call(form);
  const result = await api<{ id?: string }>(c.path, { method: c.method, body: c.body, idempotencyKey: key });
  if (result.status === 401) redirect("/sign-in?error=AUTHENTICATION_REQUIRED");
  return { c, result, error: result.error as Failure | null };
}

function refresh(form: FormData) {
  revalidatePath("/sessions", "layout");
  if (text(form, "op") === "cadence") revalidatePath(`/circles/${text(form, "circle_id")}`);
}

/** Plain forms: buttons with ids and versions only. */
export async function act(form: FormData) {
  const { c, result, error } = await run(form, text(form, "idempotency_key") || randomUUID());
  refresh(form);
  if (!error) redirect(c.next(result.data ?? {}));
  const back = text(form, "return_to");
  const params = new URLSearchParams({ error: error.code });
  if (error.fields?.length) params.set("fields", error.fields.join(", "));
  if (error.session_id) params.set("session", error.session_id);
  const [path, anchor] = (back.startsWith("/") && !back.startsWith("//") ? back : "/sessions").split("#");
  redirect(`${path}${path.includes("?") ? "&" : "?"}${params}${anchor ? `#${anchor}` : ""}`);
}

/** Forms with typed text: failures come back to the form, keeping the text. */
export async function actKeep(state: KeepState, form: FormData): Promise<KeepState> {
  const { c, result, error } = await run(form, state.key);
  refresh(form);
  if (!error) redirect(c.next(result.data ?? {}));
  const extra = error as Failure & { current_version?: number; current_recap_id?: string };
  return { key: randomUUID(), error: error.code, fields: error.fields, existing: extra.session_id,
           current: extra.current_version };
}
