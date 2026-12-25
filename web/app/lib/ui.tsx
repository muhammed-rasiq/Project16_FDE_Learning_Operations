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
  SESSION_EXISTS: "A session is already planned for that time in this circle.",
  NO_CANDIDATE_TIME: "No free time could be found from the circle's cadence. Choose a specific time instead.",
  CIRCLE_TIMEZONE_UNSUPPORTED: "The circle's time zone is not recognised, so no time can be worked out.",
  RECAP_REQUIRED: "Write the recap before publishing.",
  SESSION_LOCKED: "This session can no longer be changed in that way.",
  ALREADY_ON_AGENDA: "That is already on the agenda.",
  AGENDA_FULL: "The agenda is full (100 items).",
  FOLLOWUP_NOT_OPEN: "Only open follow-ups can be carried forward.",
  RECAP_CONFLICT: "The recap was corrected by someone else first.",
  BRIEF_NOT_PUBLISHED: "The recap has not been published yet.",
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
  session_planned: "Session planned.",
  session_open: "The session has started.",
  session_close: "The session has ended. Notes and follow-ups stay editable until the recap is published.",
  session_cancel: "Session cancelled. It stays in the history with its reason.",
  session_published: "Published. Everyone in the circle can now catch up here.",
  agenda_added: "Added to the agenda.",
  agenda_moved: "Agenda order saved.",
  item_saved: "Saved.",
  followup_added: "Follow-up added.",
  followup_updated: "Follow-up updated.",
  recap_saved: "Recap saved. Review the preview, then publish.",
  recap_corrected: "Correction saved. The earlier version stays readable with your reason.",
  addendum_added: "Added to the brief. The recap itself is unchanged.",
  cadence_saved: "Cadence saved. Sessions already planned keep their time.",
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
