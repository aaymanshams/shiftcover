import { fmtTime } from "../format";
import type { CalloutDetail } from "../types";

interface Item {
  at: string;
  order: number;
  kind: "event" | "out" | "in" | "timer";
  title: string;
  body?: string;
  tag?: string;
  caregiverId?: number | null;
}

const EVENT_TITLES: Record<string, string> = {
  callout_created: "Callout created",
  candidates_ranked: "Candidates ranked",
  wave_sent: "Offers sent",
  wave_timeout: "Wave timed out",
  offer_declined: "Declined",
  counter_offer: "Counter-offer",
  escalated: "Escalated to on-call scheduler",
  accept_too_late: "Late acceptance",
  backup_accept: "Backup acceptance",
  accept_rejected: "Acceptance refused by rules",
  approved: "Approved by scheduler",
  manual_assign: "Assigned by scheduler",
  counter_accepted: "Later start accepted",
  safety_block: "LLM draft blocked by safety check",
  candidate_dropped: "Candidate dropped",
  agent_unsure: "Agent unsure",
  llm_error: "LLM error (template used)",
};

export function Timeline({
  detail,
  onPickCaregiver,
}: {
  detail: CalloutDetail;
  onPickCaregiver: (id: number) => void;
}) {
  const items: Item[] = [];
  for (const e of detail.audit) {
    if (e.kind === "state_change") {
      items.push({
        at: e.sim_time,
        order: 1e9 + e.id,
        kind: "event",
        title: `State: ${String(e.data.old)} -> ${String(e.data.new)}`,
        body: e.reason,
      });
    } else {
      items.push({
        at: e.sim_time,
        order: 1e9 + e.id,
        kind: "event",
        title: EVENT_TITLES[e.kind] ?? e.kind,
        body: e.kind === "escalated" ? undefined : e.reason,
      });
    }
  }
  for (const m of detail.messages) {
    const who =
      m.party === "caregiver" ? (m.name ?? "caregiver") : m.party === "family" ? "family" : "on-call scheduler";
    const intents = m.parsed?.items?.map((i) => i.intent).join(", ");
    items.push({
      at: m.sim_time,
      order: (m.direction === "in" ? 0 : 2e9) + m.id,
      kind: m.direction,
      title: m.direction === "in" ? `From ${who}` : `To ${who}`,
      body: m.body,
      tag: m.direction === "in" ? intents : [m.kind, m.source === "llm" ? "LLM wording" : null].filter(Boolean).join(" · "),
      caregiverId: m.caregiver_id,
    });
  }
  for (const t of detail.timers.filter((t) => t.status === "pending")) {
    items.push({
      at: t.due_at,
      order: Number.MAX_SAFE_INTEGER,
      kind: "timer",
      title: t.kind === "deadline" ? "Deadline: escalate if still open" : "Next wave if nobody accepts",
    });
  }
  items.sort((a, b) => a.at.localeCompare(b.at) || a.order - b.order);

  return (
    <ol className="timeline">
      {items.map((it, i) => (
        <li key={i} className={`tl tl-${it.kind}`}>
          <span className="tl-time">{fmtTime(it.at)}</span>
          <div>
            <div className="tl-title">
              {it.caregiverId ? (
                <button className="link" onClick={() => onPickCaregiver(it.caregiverId!)}>
                  {it.title}
                </button>
              ) : (
                it.title
              )}
              {it.tag && <span className="tag">{it.tag}</span>}
            </div>
            {it.body && <div className="tl-body">{it.body}</div>}
          </div>
        </li>
      ))}
    </ol>
  );
}
