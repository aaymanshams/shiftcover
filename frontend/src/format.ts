const TZ = "America/Chicago";

const timeFmt = new Intl.DateTimeFormat("en-US", {
  timeZone: TZ,
  hour: "numeric",
  minute: "2-digit",
});
const dayTimeFmt = new Intl.DateTimeFormat("en-US", {
  timeZone: TZ,
  weekday: "short",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

export const fmtTime = (iso: string) => timeFmt.format(new Date(iso));
export const fmtDayTime = (iso: string) => dayTimeFmt.format(new Date(iso));

export function minutesBetween(a: string, b: string): number {
  return Math.round((new Date(b).getTime() - new Date(a).getTime()) / 60000);
}

export function pct(x: number | null | undefined): string {
  return x == null ? "n/a" : `${Math.round(x * 100)}%`;
}

export const STATE_LABEL: Record<string, string> = {
  open: "Open",
  outreach: "Contacting",
  pending_approval: "Needs approval",
  escalated: "Escalated",
  filled: "Filled",
  cancelled: "Cancelled",
};

export const ESCALATION_LABEL: Record<string, string> = {
  vip: "VIP client",
  no_candidates: "No eligible caregiver",
  exhausted: "Nobody accepted",
  deadline: "Deadline reached",
};

export const PERSONA_LABEL: Record<string, string> = {
  fast_responder: "fast responder",
  typical: "typical",
  never_replies: "never replies",
  spanish_speaker: "Spanish speaker",
  counter_offer: "always counter-offers",
  slow_decliner: "slow, usually declines",
};

export const SKILL_LABEL: Record<string, string> = {
  dementia_care: "dementia care",
  hoyer_lift: "Hoyer lift",
  transfers: "transfers",
  cooking: "cooking",
};
