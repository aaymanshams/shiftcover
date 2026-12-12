import { useState } from "react";
import { ApiError, api } from "../api";
import { ESCALATION_LABEL, fmtTime } from "../format";
import type { CalloutDetail as Detail, Candidate, OfferRow } from "../types";
import { StateChip } from "./CalloutList";
import { Timeline } from "./Timeline";

interface Props {
  detail: Detail | null;
  onChange: () => void;
  onNotice: (text: string) => void;
  onPickCaregiver: (id: number) => void;
}

const ACTIVE = ["open", "outreach", "pending_approval", "escalated"];

export function CalloutDetail({ detail, onChange, onNotice, onPickCaregiver }: Props) {
  if (!detail) return <p className="muted pad">Select a callout on the left.</p>;
  const d = detail;
  return (
    <div className="detail">
      <div className="detail-head">
        <div className="row">
          <StateChip state={d.state} />
          <h2>
            #{d.id} · {d.shift}
          </h2>
          {d.vip && <span className="chip vip">VIP</span>}
        </div>
        <div className="muted">
          Client {d.client} ({d.client_area}) · {d.original} called out ({d.reason ?? "no reason"}) at{" "}
          {fmtTime(d.created_at)} · escalate by {fmtTime(d.deadline_at)}
        </div>
        <div className="muted small">
          LLM for this callout: {d.llm.calls} calls, {d.llm.tokens.toLocaleString()} tokens, $
          {d.llm.cost_usd.toFixed(4)}
        </div>
      </div>

      {ACTIVE.includes(d.state) && (
        <Actions detail={d} onChange={onChange} onNotice={onNotice} />
      )}

      {d.escalation_summary && d.state === "escalated" && (
        <div className="callout-box warn">
          <b>Escalated: {ESCALATION_LABEL[d.escalation_reason ?? ""] ?? d.escalation_reason}</b>
          <pre>{d.escalation_summary}</pre>
        </div>
      )}

      <section>
        <h3>Timeline</h3>
        <Timeline detail={d} onPickCaregiver={onPickCaregiver} />
      </section>

      <section>
        <h3>Candidates</h3>
        <Candidates candidates={d.candidates} offers={d.offers_list} onPick={onPickCaregiver} />
      </section>
    </div>
  );
}

function Actions({ detail, onChange, onNotice }: Omit<Props, "onPickCaregiver"> & { detail: Detail }) {
  const [assignee, setAssignee] = useState<number | "">("");
  const [failures, setFailures] = useState<{ code: string; detail: string }[] | null>(null);
  const [override, setOverride] = useState("");
  const base = `/api/callouts/${detail.id}`;

  async function act(path: string, body: unknown = {}, done = "Done.") {
    try {
      await api.post(path, body);
      setFailures(null);
      onNotice(done);
      onChange();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const d = e.detail as { failures?: { code: string; detail: string }[] };
        setFailures(d?.failures?.length ? d.failures : null);
      }
      onNotice(e instanceof Error ? e.message : String(e));
    }
  }

  const counters = detail.offers_list.filter((o) => o.status === "counter");
  const eligible = detail.candidates.filter((c) => c.eligible).slice(0, 12);
  const everyone = detail.candidates;

  return (
    <div className="actions">
      {detail.state === "pending_approval" && (
        <>
          <button className="primary" onClick={() => act(`${base}/approve`, {}, "Approved.")}>
            Approve {detail.pending_caregiver}
          </button>
          <button onClick={() => act(`${base}/reject`, { note: "scheduler chose someone else" }, "Rejected; outreach continues.")}>
            Reject
          </button>
        </>
      )}
      {detail.state === "escalated" && (
        <button onClick={() => act(`${base}/resume`, {}, "Outreach resumed.")}>Let the agent keep contacting</button>
      )}
      {counters.map((o) => (
        <button key={o.id} onClick={() => act(`${base}/accept-counter`, { offer_id: o.id }, "Later start accepted.")}>
          Accept {o.name}'s start at {o.counter_start ? fmtTime(o.counter_start) : "?"}
        </button>
      ))}
      <span className="group">
        <select
          aria-label="Assign caregiver"
          value={assignee}
          onChange={(e) => {
            setAssignee(e.target.value ? Number(e.target.value) : "");
            setFailures(null);
          }}
        >
          <option value="">Assign manually...</option>
          <optgroup label="Eligible">
            {eligible.map((c) => (
              <option key={c.caregiver_id} value={c.caregiver_id}>
                #{c.rank} {c.name} ({c.score.toFixed(2)})
              </option>
            ))}
          </optgroup>
          <optgroup label="Not eligible (needs override reason)">
            {everyone
              .filter((c) => !c.eligible)
              .map((c) => (
                <option key={c.caregiver_id} value={c.caregiver_id}>
                  {c.name}
                </option>
              ))}
          </optgroup>
        </select>
        <button
          disabled={assignee === ""}
          onClick={() => act(`${base}/assign`, { caregiver_id: assignee, override_reason: override }, "Assigned.")}
        >
          Assign
        </button>
      </span>
      <button
        className="subtle"
        onClick={() => {
          const note = prompt("Why is the visit cancelled? (e.g. family will cover)");
          if (note !== null) act(`${base}/cancel`, { note }, "Visit cancelled.");
        }}
      >
        Cancel visit
      </button>
      {failures && (
        <div className="callout-box warn">
          <b>This caregiver breaks hard rules:</b>
          <ul>
            {failures.map((f) => (
              <li key={f.code}>
                {f.code}: {f.detail}
              </li>
            ))}
          </ul>
          <input
            placeholder="Reason to override (logged in the audit trail)"
            value={override}
            onChange={(e) => setOverride(e.target.value)}
          />
          <span className="muted small"> then press Assign again.</span>
        </div>
      )}
    </div>
  );
}

const COMPONENT_ORDER = ["distance", "preferred", "continuity", "reliability", "hours_balance"];

function Candidates({
  candidates,
  offers,
  onPick,
}: {
  candidates: Candidate[];
  offers: OfferRow[];
  onPick: (id: number) => void;
}) {
  const [showExcluded, setShowExcluded] = useState(false);
  const offerBy = new Map(offers.map((o) => [o.caregiver_id, o]));
  const eligible = candidates.filter((c) => c.eligible);
  const excluded = candidates.filter((c) => !c.eligible);
  return (
    <div>
      <table className="cands">
        <thead>
          <tr>
            <th>#</th>
            <th>Caregiver</th>
            <th>Score</th>
            <th title="distance · preferred · continuity · reliability · hours balance">Breakdown</th>
            <th>Facts</th>
            <th>Offer</th>
          </tr>
        </thead>
        <tbody>
          {eligible.slice(0, 15).map((c) => {
            const offer = offerBy.get(c.caregiver_id);
            const f = c.breakdown.facts;
            return (
              <tr key={c.caregiver_id}>
                <td>{c.rank}</td>
                <td>
                  <button className="link" onClick={() => onPick(c.caregiver_id)}>
                    {c.name}
                  </button>
                </td>
                <td>{c.score.toFixed(2)}</td>
                <td>
                  <div className="bar" aria-label={`score ${c.score}`}>
                    {COMPONENT_ORDER.map((k) => {
                      const comp = c.breakdown.components[k];
                      return (
                        <span
                          key={k}
                          className={`seg seg-${k}`}
                          style={{ width: `${(comp?.points ?? 0) * 100}%` }}
                          title={`${k}: ${comp?.value} x ${comp?.weight} = ${comp?.points}`}
                        />
                      );
                    })}
                  </div>
                </td>
                <td className="small muted">
                  {f.distance_km} km · {String(f.past_visits_with_client)} visits · {f.hours_booked_this_week}h this wk
                  {f.preferred_by_client ? " · preferred" : ""}
                </td>
                <td className="small">{offer ? `${offer.status} (w${offer.wave})` : ""}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div className="legend small muted">
        {COMPONENT_ORDER.map((k) => (
          <span key={k}>
            <span className={`swatch seg-${k}`} /> {k.replace("_", " ")}
          </span>
        ))}
      </div>
      <button className="link small" onClick={() => setShowExcluded(!showExcluded)}>
        {showExcluded ? "Hide" : "Show"} {excluded.length} excluded caregivers and why
      </button>
      {showExcluded && (
        <ul className="excluded small">
          {excluded.map((c) => (
            <li key={c.caregiver_id}>
              <b>{c.name}</b>: {c.failures.map((f) => f.detail).join("; ")}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
