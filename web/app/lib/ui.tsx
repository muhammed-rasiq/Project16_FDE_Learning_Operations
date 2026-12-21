// Shared UI pieces: readable error/notice messages and safe denial.
import Link from "next/link";
import type { ApiError } from "./api";

const MESSAGES: Record<string, string> = {
  NOT_FOUND: "This item does not exist or is not available to you.",
  FORBIDDEN: "Your current role does not allow this action.",
  VERSION_CONFLICT: "Someone else changed this record after you opened it. The latest version is shown below; review it and try again.",
  IDEMPOTENCY_KEY_REUSED: "This form was already submitted with different values. The page has been refreshed; try again.",
  ALREADY_MEMBER: "That person is already a member of this organization.",
  ALREADY_IN_CIRCLE: "That person is already in this circle.",
  DUPLICATE_KEY: "A circle with that key already exists.",
  DUPLICATE_REFERENCE: "A project reference with that key already exists.",
  GRANT_ALREADY_ACTIVE: "That grant is already active.",
  MEMBERSHIP_NOT_ACTIVE: "Only active members can receive circles or grants.",
  LAST_ADMIN: "The organization must keep at least one active administrator.",
  INVALID_TRANSITION: "That status change is not allowed.",
  INVALID_REQUEST: "Some fields are missing or invalid.",
  NO_CHANGES: "There was nothing to change.",
  SIGN_IN_FAILED: "Sign-in failed. Check the person and organization.",
  AUTHENTICATION_REQUIRED: "Your session has ended. Please sign in again.",
  CSRF_REJECTED: "The request could not be verified. Reload the page and try again.",
  UNAVAILABLE: "The service is unavailable. Try again shortly.",
  CHECKIN_EXISTS: "You already have an update in this circle today for this context. Add to it instead of starting another.",
  REVISION_CONFLICT: "This update was changed somewhere else (perhaps in another tab) after you opened it.",
  CHECKIN_WITHDRAWN: "This update has been withdrawn and can no longer be changed.",
  ALREADY_SUBMITTED: "A shared update cannot go back to being a draft.",
};

const NOTICES: Record<string, string> = {
  invited: "Invitation created.",
  member_updated: "Member updated.",
  circle_created: "Circle created.",
  circle_member_added: "Circle roster updated.",
  project_created: "Project reference created.",
  grants_saved: "Project access saved.",
  signed_out: "You have signed out.",
  shared: "Shared with your circle.",
  saved_private: "Saved as a private reflection. Only you can see it.",
  draft_saved: "Draft saved. Only you can see it until you share it.",
  updated: "Update saved. The earlier version stays in its history.",
  withdrawn: "Update withdrawn. It is hidden from everyone else.",
};

export function messageFor(code: string): string {
  return MESSAGES[code] ?? "The request could not be completed.";
}

type Search = Record<string, string | string[] | undefined>;

export function Feedback({ search }: { search: Search }) {
  const error = typeof search.error === "string" ? search.error : null;
  const notice = typeof search.notice === "string" ? search.notice : null;
  const fields = typeof search.fields === "string" ? search.fields : null;
  if (error) return <p className="notice error" role="alert">{messageFor(error)}
    {fields ? <> Fields: <code>{fields}</code>.</> : null}</p>;
  if (notice && NOTICES[notice]) return <p className="notice ok" role="status">{NOTICES[notice]}</p>;
  return null;
}

export function Denied({ error }: { error: ApiError | null }) {
  return <section aria-labelledby="denied">
    <h2 id="denied">Not available</h2>
    <p className="notice" role="status">{messageFor(error?.code ?? "UNAVAILABLE")}</p>
    <p><Link href="/workspace">Back to my workspace</Link></p>
  </section>;
}

export function newKey(): string {
  return crypto.randomUUID();
}

export function label(value: string): string {
  return value.replace(/_/g, " ");
}
