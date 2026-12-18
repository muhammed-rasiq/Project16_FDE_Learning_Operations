// Server-side API access. The browser only talks to this Next.js server; the API
// session and CSRF cookies are forwarded from the incoming request on every call.
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

export const API_ORIGIN = process.env.FDE_API_ORIGIN ?? "http://127.0.0.1:8000";
export const SESSION_COOKIE = "fde_session";
export const CSRF_COOKIE = "fde_csrf";

export type ApiError = { code: string; current_version?: number; fields?: string[] };
export type ApiResult<T> = { status: number; data: T | null; error: ApiError | null };

type Options = { method?: "GET" | "POST" | "PUT" | "PATCH"; body?: unknown; idempotencyKey?: string };

export async function api<T>(path: string, options: Options = {}): Promise<ApiResult<T>> {
  const jar = await cookies();
  const session = jar.get(SESSION_COOKIE)?.value;
  const csrf = jar.get(CSRF_COOKIE)?.value;
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  const sent = [session && `${SESSION_COOKIE}=${session}`, csrf && `${CSRF_COOKIE}=${csrf}`].filter(Boolean);
  if (sent.length) headers.Cookie = sent.join("; ");
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    if (csrf) headers["X-CSRF-Token"] = csrf;
    if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
  }
  try {
    const response = await fetch(new URL(path, API_ORIGIN), {
      method, headers, cache: "no-store", signal: AbortSignal.timeout(5000),
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
    const raw = await response.text();
    const parsed = raw ? JSON.parse(raw) : null;
    if (response.ok) return { status: response.status, data: parsed as T, error: null };
    return { status: response.status, data: null, error: (parsed?.error as ApiError) ?? { code: "UNAVAILABLE" } };
  } catch {
    return { status: 503, data: null, error: { code: "UNAVAILABLE" } };
  }
}

export type Capabilities = {
  principal: { display_name: string };
  organization: { id: string; key: string; name: string };
  roles: { role: string; scope_type: string; scope_id: string }[];
  circles: { id: string; key: string; name: string; role: string }[];
  capabilities: string[];
};

export async function currentSession(): Promise<Capabilities | null> {
  const jar = await cookies();
  if (!jar.get(SESSION_COOKIE)) return null;
  const result = await api<Capabilities>("/api/v1/session/capabilities");
  return result.data;
}

export async function requireSession(): Promise<Capabilities> {
  const session = await currentSession();
  if (!session) redirect("/sign-in");
  return session;
}

export function can(session: Capabilities | null, capability: string): boolean {
  return Boolean(session?.capabilities.includes(capability));
}
