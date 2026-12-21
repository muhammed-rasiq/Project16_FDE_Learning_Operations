"use server";
// P02 form actions. Unlike the P01 forms, these return their state to the form instead of
// redirecting on failure, so whatever the person typed stays in the form after a validation error,
// a duplicate or a conflict. Narrative text is never placed in a URL.
import { randomUUID } from "node:crypto";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { api } from "../lib/api";

export type FormState = {
  key: string;              // Idempotency-Key for the next submit; renewed after every failure
  error?: string;
  fields?: string[];
  existingId?: string;      // CHECKIN_EXISTS: the person's own update for this window
  expected?: number;        // revision to base the next edit on (updated after a conflict)
};

type Saved = { id: string; status: string; circle: { id: string }; current: { visibility: string } };

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

function content(form: FormData) {
  const links = text(form, "evidence_links").split(/\r?\n/).map(l => l.trim()).filter(Boolean);
  const body: Record<string, unknown> = {
    summary: text(form, "summary"),
    detail: text(form, "detail") || null,
    intent: text(form, "intent") || null,
    visibility: text(form, "visibility") === "private" ? "private" : "circle",
    submit: text(form, "mode") !== "draft",
  };
  if (links.length) body.evidence_links = links;
  return body;
}

function failed(status: number, error: { code: string; fields?: string[]; checkin_id?: string;
                                         current_revision?: number } | null, expected?: number): FormState {
  if (status === 401) redirect("/sign-in?error=AUTHENTICATION_REQUIRED");
  return { key: randomUUID(), error: error?.code ?? "UNAVAILABLE", fields: error?.fields,
           existingId: error?.checkin_id, expected: error?.current_revision ?? expected };
}

function noticeFor(saved: Saved): string {
  if (saved.status === "draft") return "draft_saved";
  return saved.current.visibility === "private" ? "saved_private" : "shared";
}

export async function shareUpdate(state: FormState, form: FormData): Promise<FormState> {
  const body = content(form);
  body.circle_id = text(form, "circle_id");
  if (text(form, "project_ref_id")) body.project_ref_id = text(form, "project_ref_id");
  const result = await api<Saved>("/api/v1/check-ins", { method: "POST", body, idempotencyKey: state.key });
  if (!result.data) return failed(result.status, result.error as never);
  revalidatePath("/learning");
  redirect(`/learning?circle=${encodeURIComponent(result.data.circle.id)}&notice=${noticeFor(result.data)}` +
           `&update=${encodeURIComponent(result.data.id)}`);
}

export async function reviseUpdate(state: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "checkin_id");
  const expected = state.expected ?? Number(text(form, "expected_revision"));
  const body = { ...content(form), expected_revision: expected };
  const result = await api<Saved>(`/api/v1/check-ins/${encodeURIComponent(id)}/revisions`,
                                  { method: "POST", body, idempotencyKey: state.key });
  if (!result.data) {
    revalidatePath(`/learning/updates/${id}`);   // show the latest version above the kept text
    return failed(result.status, result.error as never, expected);
  }
  revalidatePath("/learning");
  redirect(`/learning/updates/${encodeURIComponent(id)}?notice=${result.data.status === "draft" ? "draft_saved" : "updated"}`);
}

export async function withdrawUpdate(state: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "checkin_id");
  const expected = state.expected ?? Number(text(form, "expected_revision"));
  const result = await api<Saved>(`/api/v1/check-ins/${encodeURIComponent(id)}/withdraw`,
                                  { method: "POST", body: { expected_revision: expected }, idempotencyKey: state.key });
  if (!result.data) {
    revalidatePath(`/learning/updates/${id}`);
    return failed(result.status, result.error as never, expected);
  }
  revalidatePath("/learning");
  redirect(`/learning/updates/${encodeURIComponent(id)}?notice=withdrawn`);
}
