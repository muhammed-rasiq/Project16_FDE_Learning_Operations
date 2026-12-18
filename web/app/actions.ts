"use server";
// Form actions. Each one calls the API with the user's own session, then returns to the page
// with either a notice or a readable error code. Every form carries its own Idempotency-Key, so
// a double submit replays the first result instead of repeating the change.
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { API_ORIGIN, CSRF_COOKIE, SESSION_COOKIE, api, type ApiResult } from "./lib/api";

function field(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
}

function returnPath(form: FormData, fallback: string): string {
  const path = field(form, "return_to");
  return path.startsWith("/") && !path.startsWith("//") ? path : fallback;
}

function finish(result: ApiResult<unknown>, path: string, notice: string): never {
  if (result.status === 401) redirect("/sign-in?error=AUTHENTICATION_REQUIRED");
  const params = new URLSearchParams();
  if (result.error) {
    params.set("error", result.error.code);
    if (result.error.fields?.length) params.set("fields", result.error.fields.join(", "));
  } else {
    params.set("notice", notice);
  }
  redirect(`${path}?${params}`);
}

export async function signIn(form: FormData) {
  let response: Response;
  try {
    response = await fetch(new URL("/api/v1/session/dev-sign-in", API_ORIGIN), {
      method: "POST", headers: { "Content-Type": "application/json" }, cache: "no-store",
      body: JSON.stringify({ subject: field(form, "subject"), org_key: field(form, "org_key") }),
    });
  } catch {
    redirect("/sign-in?error=UNAVAILABLE");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    redirect(`/sign-in?error=${encodeURIComponent(body?.error?.code ?? "UNAVAILABLE")}`);
  }
  const jar = await cookies();
  for (const header of response.headers.getSetCookie()) {
    const [pair, ...attributes] = header.split(";");
    const [name, value] = pair.split("=", 2).map(part => part.trim());
    if (name !== SESSION_COOKIE && name !== CSRF_COOKIE) continue;
    const maxAge = Number(attributes.find(a => a.trim().toLowerCase().startsWith("max-age="))?.split("=")[1]);
    jar.set(name, value, { httpOnly: name === SESSION_COOKIE, sameSite: "lax", path: "/",
      maxAge: Number.isFinite(maxAge) ? maxAge : undefined });
  }
  redirect("/workspace");
}

export async function signOut() {
  await api("/api/v1/session/sign-out", { method: "POST" });
  const jar = await cookies();
  jar.delete(SESSION_COOKIE);
  jar.delete(CSRF_COOKIE);
  redirect("/sign-in?notice=signed_out");
}

export async function inviteMember(form: FormData) {
  const result = await api("/api/v1/admin/invitations", {
    method: "POST", idempotencyKey: field(form, "idempotency_key"),
    body: { subject: field(form, "subject"), display_name: field(form, "display_name") },
  });
  finish(result, "/admin/members", "invited");
}

export async function updateMembership(form: FormData) {
  const id = field(form, "membership_id");
  const body: Record<string, unknown> = { version: Number(field(form, "version")) };
  if (field(form, "status")) body.status = field(form, "status");
  if (field(form, "revoke_grant_id")) body.revoke_role_grant_ids = [field(form, "revoke_grant_id")];
  if (field(form, "add_grant")) {
    const [role, scope_id] = field(form, "add_grant").split("|");
    body.add_role_grants = [{ role, scope_id }];
  }
  const result = await api(`/api/v1/admin/memberships/${encodeURIComponent(id)}`, {
    method: "PATCH", idempotencyKey: field(form, "idempotency_key"), body,
  });
  finish(result, `/admin/members/${encodeURIComponent(id)}`, "member_updated");
}

export async function createCircle(form: FormData) {
  const result = await api("/api/v1/circles", {
    method: "POST", idempotencyKey: field(form, "idempotency_key"),
    body: {
      key: field(form, "key"), name: field(form, "name"), timezone: field(form, "timezone"),
      cadence: { frequency: field(form, "frequency"), weekday: Number(field(form, "weekday")),
                 local_time: field(form, "local_time") },
    },
  });
  finish(result, "/circles", "circle_created");
}

export async function addCircleMember(form: FormData) {
  const circleId = field(form, "circle_id");
  const body: Record<string, unknown> = { membership_id: field(form, "membership_id"), role: field(form, "role") };
  if (field(form, "transfer_from_circle_id")) body.transfer_from_circle_id = field(form, "transfer_from_circle_id");
  const result = await api(`/api/v1/circles/${encodeURIComponent(circleId)}/members`, {
    method: "POST", idempotencyKey: field(form, "idempotency_key"), body,
  });
  finish(result, `/circles/${encodeURIComponent(circleId)}`, "circle_member_added");
}

export async function createProjectReference(form: FormData) {
  const result = await api("/api/v1/project-references", {
    method: "POST", idempotencyKey: field(form, "idempotency_key"),
    body: { source_kind: "manual", external_key: field(form, "external_key"), title: field(form, "title"),
            classification: field(form, "classification") },
  });
  finish(result, "/projects", "project_created");
}

export async function saveProjectGrants(form: FormData) {
  const refId = field(form, "ref_id");
  const grants: { membership_id: string; rights: string }[] = [];
  for (const [name, value] of form.entries()) {
    if (name.startsWith("rights:") && typeof value === "string" && value) {
      grants.push({ membership_id: name.slice("rights:".length), rights: value });
    }
  }
  const result = await api(`/api/v1/project-references/${encodeURIComponent(refId)}/grants`, {
    method: "PUT", idempotencyKey: field(form, "idempotency_key"),
    body: { version: Number(field(form, "version")), grants },
  });
  finish(result, returnPath(form, "/projects"), "grants_saved");
}
