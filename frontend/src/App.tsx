import { useEffect, useState } from "react";
import { CalloutDetail } from "./components/CalloutDetail";
import { CalloutList } from "./components/CalloutList";
import { Header } from "./components/Header";
import { ApprovalsPanel, AuditPanel, MetricsPanel } from "./components/Panels";
import { Phone } from "./components/Phone";
import { usePoll } from "./hooks";
import type {
  AppState,
  AuditRow,
  CalloutDetail as Detail,
  CalloutSummary,
  CaregiverRow,
  Metrics,
} from "./types";

type Tab = "callout" | "approvals" | "audit" | "metrics";

export default function App() {
  const { data: state, refresh: refreshState } = usePoll<AppState>("/api/state", 1000);
  const { data: callouts, refresh: refreshCallouts } = usePoll<CalloutSummary[]>("/api/callouts", 1500);
  const { data: caregivers } = usePoll<CaregiverRow[]>("/api/caregivers", 5000);
  const [selected, setSelected] = useState<number | null>(null);
  const [tab, setTab] = useState<Tab>("callout");
  const [phoneOf, setPhoneOf] = useState(1);
  const [notice, setNotice] = useState<string | null>(null);

  const { data: detail, refresh: refreshDetail } = usePoll<Detail>(
    tab === "callout" && selected ? `/api/callouts/${selected}` : null,
    1500,
  );
  const { data: approvals } = usePoll<CalloutSummary[]>(tab === "approvals" ? "/api/approvals" : null, 2000);
  const { data: audit } = usePoll<AuditRow[]>(tab === "audit" ? "/api/audit?limit=300" : null, 2000);
  const { data: metrics } = usePoll<Metrics>(tab === "metrics" ? "/api/metrics" : null, 3000);

  // Follow the newest callout when nothing is selected, so the guided demo is visible at once.
  useEffect(() => {
    if (!callouts?.length) {
      if (callouts) setSelected(null);
      return;
    }
    if (selected === null || !callouts.some((c) => c.id === selected)) {
      setSelected(callouts[0].id);
    }
  }, [callouts, selected]);

  useEffect(() => {
    if (!notice) return;
    const id = window.setTimeout(() => setNotice(null), 6000);
    return () => window.clearTimeout(id);
  }, [notice]);

  const pendingCount = callouts?.filter((c) => c.state === "pending_approval" || c.state === "escalated").length ?? 0;

  function refreshAll() {
    refreshState();
    refreshCallouts();
    refreshDetail();
  }

  return (
    <div className="app">
      <div className="banner">
        Demo with fictional data. The agency, clients, caregivers, addresses and phone numbers are made up. Everyone
        viewing this page shares one database, which resets nightly.
      </div>
      <Header state={state} onChange={refreshAll} onNotice={setNotice} />
      {notice && (
        <div className="notice" role="status">
          {notice}
        </div>
      )}
      <main className="layout">
        <aside className="col board">
          <h3 className="col-title">Callouts</h3>
          <CalloutList
            callouts={callouts}
            selected={selected}
            onSelect={(id) => {
              setSelected(id);
              setTab("callout");
            }}
          />
        </aside>
        <section className="col main-col">
          <nav className="tabs">
            {(
              [
                ["callout", "Callout"],
                ["approvals", `Needs a human${pendingCount ? ` (${pendingCount})` : ""}`],
                ["audit", "Audit log"],
                ["metrics", "Metrics"],
              ] as [Tab, string][]
            ).map(([key, label]) => (
              <button key={key} className={tab === key ? "active" : ""} onClick={() => setTab(key)}>
                {label}
              </button>
            ))}
          </nav>
          {tab === "callout" && (
            <CalloutDetail
              detail={selected ? detail : null}
              onChange={refreshAll}
              onNotice={setNotice}
              onPickCaregiver={setPhoneOf}
            />
          )}
          {tab === "approvals" && (
            <ApprovalsPanel
              rows={approvals}
              onOpen={(id) => {
                setSelected(id);
                setTab("callout");
              }}
            />
          )}
          {tab === "audit" && <AuditPanel rows={audit} />}
          {tab === "metrics" && <MetricsPanel metrics={metrics} />}
        </section>
        <aside className="col side">
          <h3 className="col-title">Phone simulator</h3>
          <Phone
            caregivers={caregivers}
            selected={phoneOf}
            onSelect={setPhoneOf}
            onNotice={setNotice}
            whatsappCaregiverId={state?.whatsapp_enabled ? state.whatsapp_caregiver_id : null}
          />
        </aside>
      </main>
    </div>
  );
}
