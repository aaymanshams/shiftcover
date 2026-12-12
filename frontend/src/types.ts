export type CalloutState =
  | "open"
  | "outreach"
  | "pending_approval"
  | "escalated"
  | "filled"
  | "cancelled";

export interface AgencySettings {
  name: string;
  city: string;
  timezone: string;
  auto_assign: boolean;
  allow_overtime: boolean;
  personas_enabled: boolean;
  wave_size: number;
  wave_interval_minutes: number;
  escalation_lead_minutes: number;
  oncall_name: string;
}

export interface AppState {
  clock: { now: string; speed: number; paused: boolean };
  agency: AgencySettings;
  llm: {
    provider: string;
    model: string;
    configured: string;
    spent_today_usd: number;
    daily_budget_usd: number;
  };
  whatsapp_enabled: boolean;
  whatsapp_caregiver_id: number;
}

export interface CalloutSummary {
  id: number;
  state: CalloutState;
  shift: string;
  shift_start: string;
  client: string;
  client_area: string;
  vip: boolean;
  original: string | null;
  reason: string | null;
  wave: number;
  filled_by: string | null;
  pending_caregiver: string | null;
  resolved_by: string | null;
  escalation_reason: string | null;
  created_at: string;
  deadline_at: string;
  filled_at: string | null;
  offers: Record<string, number>;
}

export interface ScoreComponent {
  value: number;
  weight: number;
  points: number;
}

export interface Candidate {
  caregiver_id: number;
  name: string;
  eligible: boolean;
  rank: number | null;
  score: number;
  failures: { code: string; detail: string }[];
  breakdown: {
    total: number;
    components: Record<string, ScoreComponent>;
    facts: Record<string, number | boolean>;
  };
}

export interface OfferRow {
  id: number;
  caregiver_id: number;
  name: string;
  wave: number;
  status: string;
  sent_at: string;
  responded_at: string | null;
  response_text: string | null;
  decline_reason: string | null;
  counter_start: string | null;
}

export interface MessageRow {
  id: number;
  sim_time: string;
  direction: "in" | "out";
  party: "caregiver" | "family" | "scheduler";
  caregiver_id: number | null;
  body: string;
  callout_id: number | null;
  channel: string;
  kind: string | null;
  source: string | null;
  name?: string | null;
  parsed?: { items: { intent: string }[] } | null;
}

export interface AuditRow {
  id: number;
  sim_time: string;
  kind: string;
  reason: string;
  callout_id: number | null;
  data: Record<string, unknown>;
}

export interface CalloutDetail extends CalloutSummary {
  escalation_summary: string | null;
  candidates: Candidate[];
  offers_list: OfferRow[];
  messages: MessageRow[];
  audit: AuditRow[];
  timers: { kind: string; due_at: string; status: string }[];
  llm: { cost_usd: number; tokens: number; calls: number };
}

export interface CaregiverRow {
  id: number;
  name: string;
  persona: string;
  language: string;
  skills: string[];
  neighborhood: string;
  last_message_id: number | null;
}

export interface Metrics {
  callouts: number;
  by_state: Record<string, number>;
  filled: number;
  filled_by_agent: number;
  fill_rate: number | null;
  agent_fill_rate: number | null;
  escalation_rate: number | null;
  median_minutes_to_fill: number | null;
  messages_per_fill: number | null;
  llm_cost_usd: number;
  llm_cost_per_callout: number | null;
}
