import { ESCALATION_LABEL, fmtDayTime, pct } from "../format";
import type { AuditRow, CalloutSummary, Metrics } from "../types";
import { StateChip } from "./CalloutList";

export function MetricsPanel({ metrics }: { metrics: Metrics | null }) {
  if (!metrics) return <p className="muted pad">Loading...</p>;
  const tiles = [
    ["Callouts", String(metrics.callouts)],
    ["Fill rate", pct(metrics.fill_rate)],
    ["Filled by agent alone", pct(metrics.agent_fill_rate)],
    ["Median time to fill", metrics.median_minutes_to_fill == null ? "n/a" : `${metrics.median_minutes_to_fill} min`],
    ["Escalation rate", pct(metrics.escalation_rate)],
    ["Messages per fill", metrics.messages_per_fill == null ? "n/a" : String(metrics.messages_per_fill)],
    ["LLM cost per callout", metrics.llm_cost_per_callout == null ? "n/a" : `$${metrics.llm_cost_per_callout.toFixed(4)}`],
    ["LLM cost total", `$${metrics.llm_cost_usd.toFixed(4)}`],
  ];
  return (
    <div className="pad">
      <div className="tiles">
        {tiles.map(([label, value]) => (
          <div key={label} className="tile">
            <div className="tile-value">{value}</div>
            <div className="tile-label">{label}</div>
          </div>
        ))}
      </div>
      <p className="muted small">
        Live numbers for this demo database. The offline evaluation (200 simulated callouts against a
        call-one-by-one baseline) is in the README.
      </p>
      <div className="row wrap">
        {Object.entries(metrics.by_state).map(([state, n]) => (
          <span key={state}>
            <StateChip state={state} /> {n}
          </span>
        ))}
      </div>
    </div>
  );
}

export function AuditPanel({ rows }: { rows: AuditRow[] | null }) {
  if (!rows) return <p className="muted pad">Loading...</p>;
  return (
    <table className="audit">
      <thead>
        <tr>
          <th>Sim time</th>
          <th>Callout</th>
          <th>Event</th>
          <th>Reason</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.id}>
            <td className="nowrap">{fmtDayTime(r.sim_time)}</td>
            <td>{r.callout_id ? `#${r.callout_id}` : ""}</td>
            <td>
              <code>{r.kind}</code>
            </td>
            <td>
              {r.reason}
              <details>
                <summary className="muted small">data</summary>
                <pre>{JSON.stringify(r.data, null, 2)}</pre>
              </details>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ApprovalsPanel({
  rows,
  onOpen,
}: {
  rows: CalloutSummary[] | null;
  onOpen: (id: number) => void;
}) {
  if (!rows) return <p className="muted pad">Loading...</p>;
  if (rows.length === 0) return <p className="muted pad">Nothing needs a human right now.</p>;
  return (
    <ul className="approvals pad">
      {rows.map((c) => (
        <li key={c.id}>
          <StateChip state={c.state} /> <b>#{c.id}</b> {c.shift} · {c.client}
          {c.vip && <span className="chip vip">VIP</span>}
          <div className="muted small">
            {c.state === "pending_approval"
              ? `${c.pending_caregiver} accepted and is waiting for approval`
              : (ESCALATION_LABEL[c.escalation_reason ?? ""] ?? "Escalated")}
          </div>
          <button onClick={() => onOpen(c.id)}>Open</button>
        </li>
      ))}
    </ul>
  );
}
