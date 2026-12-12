import { ESCALATION_LABEL, STATE_LABEL, fmtTime } from "../format";
import type { CalloutSummary } from "../types";

interface Props {
  callouts: CalloutSummary[] | null;
  selected: number | null;
  onSelect: (id: number) => void;
}

const ORDER = ["pending_approval", "escalated", "outreach", "open", "filled", "cancelled"];

export function CalloutList({ callouts, selected, onSelect }: Props) {
  if (!callouts) return <p className="muted pad">Loading...</p>;
  if (callouts.length === 0) {
    return (
      <div className="empty pad">
        <p>No callouts yet.</p>
        <p className="muted">
          Press <b>Run guided demo</b> for the 60-second walkthrough, or <b>Trigger random callout</b>.
        </p>
      </div>
    );
  }
  const sorted = [...callouts].sort(
    (a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state) || b.id - a.id,
  );
  return (
    <ul className="callout-list">
      {sorted.map((c) => (
        <li key={c.id}>
          <button className={`callout-card ${selected === c.id ? "selected" : ""}`} onClick={() => onSelect(c.id)}>
            <div className="row">
              <StateChip state={c.state} />
              <span className="muted">#{c.id}</span>
              {c.vip && <span className="chip vip">VIP</span>}
            </div>
            <div className="strong">{c.shift}</div>
            <div className="muted small">
              {c.client} · {c.client_area}
            </div>
            <div className="small">
              {c.state === "filled" && <>Covered by {c.filled_by}</>}
              {c.state === "pending_approval" && <>{c.pending_caregiver} accepted, needs approval</>}
              {c.state === "escalated" && <>{ESCALATION_LABEL[c.escalation_reason ?? ""] ?? "Escalated"}</>}
              {c.state === "outreach" && (
                <>
                  Wave {c.wave} · {c.offers.pending ?? 0} waiting · {c.offers.declined ?? 0} declined
                </>
              )}
              {c.state === "cancelled" && <>Cancelled</>}
            </div>
            <div className="muted small">
              {c.original} out ({c.reason ?? "no reason"}) at {fmtTime(c.created_at)}
            </div>
          </button>
        </li>
      ))}
    </ul>
  );
}

export function StateChip({ state }: { state: string }) {
  return <span className={`chip state-${state}`}>{STATE_LABEL[state] ?? state}</span>;
}
