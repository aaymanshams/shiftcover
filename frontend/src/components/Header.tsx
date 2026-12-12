import { useState } from "react";
import { api } from "../api";
import { fmtDayTime } from "../format";
import type { AppState } from "../types";

interface Props {
  state: AppState | null;
  onChange: () => void;
  onNotice: (text: string) => void;
}

export function Header({ state, onChange, onNotice }: Props) {
  const [busy, setBusy] = useState(false);

  async function run(fn: () => Promise<unknown>, done?: string) {
    setBusy(true);
    try {
      await fn();
      if (done) onNotice(done);
      onChange();
    } catch (e) {
      onNotice(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const agency = state?.agency;
  const speed = state?.clock.speed ?? 1;

  return (
    <header className="header">
      <div className="brand">
        <h1>shiftcover</h1>
        <span className="muted">{agency ? `${agency.name}, ${agency.city}` : "loading..."}</span>
      </div>

      <div className="clock" title="Simulated agency time (America/Chicago)">
        <span className="clock-time">{state ? fmtDayTime(state.clock.now) : "--"}</span>
        <span className="muted">
          {state?.clock.paused ? "paused" : `${speed}x`}
        </span>
      </div>

      <div className="controls">
        <button
          className="primary"
          disabled={busy}
          onClick={() =>
            run(
              () => api.post("/api/demo/guided"),
              "Guided demo started: a 5 AM sick call. Watch the board and the timeline.",
            )
          }
        >
          Run guided demo
        </button>
        <button
          disabled={busy}
          onClick={() =>
            run(async () => {
              const r = await api.post<{ ok: boolean; caregiver?: string; text?: string; detail?: string }>(
                "/api/demo/random-callout",
              );
              onNotice(r.ok ? `${r.caregiver} texted: "${r.text}"` : (r.detail ?? "No shift found"));
            })
          }
        >
          Trigger random callout
        </button>
        <span className="group">
          <button disabled={busy} onClick={() => run(() => api.post("/api/clock/advance", { minutes: 15 }))}>
            +15 min
          </button>
          <button disabled={busy} onClick={() => run(() => api.post("/api/clock/advance", { minutes: 60 }))}>
            +1 h
          </button>
          <select
            aria-label="Clock speed"
            value={state?.clock.paused ? 0 : speed}
            onChange={(e) => run(() => api.post("/api/clock/speed", { speed: Number(e.target.value) }))}
          >
            {[0, 1, 5, 15, 60].map((s) => (
              <option key={s} value={s}>
                {s === 0 ? "paused" : `${s}x speed`}
              </option>
            ))}
            {![0, 1, 5, 15, 60].includes(speed) && <option value={speed}>{speed}x speed</option>}
          </select>
        </span>
        <button
          disabled={busy}
          className="subtle"
          onClick={() => {
            if (confirm("Reset all demo data? Everyone viewing the demo shares this data.")) {
              run(() => api.post("/api/demo/reset"), "Demo data reset.");
            }
          }}
        >
          Reset
        </button>
      </div>

      {agency && (
        <div className="toggles">
          <Toggle
            label="Auto-assign"
            title="Off: every acceptance waits for a scheduler's approval"
            checked={agency.auto_assign}
            onChange={(v) => run(() => api.put("/api/settings", { auto_assign: v }))}
          />
          <Toggle
            label="Simulated replies"
            title="Caregiver personas answer offers on their own"
            checked={agency.personas_enabled}
            onChange={(v) => run(() => api.put("/api/settings", { personas_enabled: v }))}
          />
          <Toggle
            label="Allow overtime"
            checked={agency.allow_overtime}
            onChange={(v) => run(() => api.put("/api/settings", { allow_overtime: v }))}
          />
          <span className="llm-badge" title="LLM used to read replies and word messages">
            {state.llm.provider === "mock"
              ? state.llm.configured === "anthropic"
                ? "LLM: mock (daily budget reached)"
                : "LLM: mock rules"
              : `LLM: ${state.llm.model} · $${state.llm.spent_today_usd.toFixed(2)} of $${state.llm.daily_budget_usd} today`}
          </span>
        </div>
      )}
    </header>
  );
}

function Toggle(props: {
  label: string;
  title?: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <label className="toggle" title={props.title}>
      <input type="checkbox" checked={props.checked} onChange={(e) => props.onChange(e.target.checked)} />
      {props.label}
    </label>
  );
}
