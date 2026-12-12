import { useState } from "react";
import { api } from "../api";
import { PERSONA_LABEL, SKILL_LABEL, fmtTime } from "../format";
import { usePoll } from "../hooks";
import type { CaregiverRow, MessageRow } from "../types";

export const SCHEDULER = -1;

interface Props {
  caregivers: CaregiverRow[] | null;
  selected: number;
  onSelect: (id: number) => void;
  onNotice: (text: string) => void;
  whatsappCaregiverId: number | null;
}

const QUICK = ["Yes, I can take it", "No sorry, can't", "I can do 9 instead of 8", "Running 15 min late", "Sick, can't make my shift today"];

export function Phone({ caregivers, selected, onSelect, onNotice, whatsappCaregiverId }: Props) {
  const isScheduler = selected === SCHEDULER;
  const path = isScheduler ? "/api/scheduler/messages" : `/api/caregivers/${selected}/messages`;
  const { data: thread, refresh } = usePoll<MessageRow[]>(path, 1500);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const cg = caregivers?.find((c) => c.id === selected);

  async function send(body: string) {
    if (!body.trim() || isScheduler) return;
    setSending(true);
    try {
      const r = await api.post<{ intents: string[]; actions: string[] }>(`/api/caregivers/${selected}/reply`, {
        text: body,
      });
      setText("");
      onNotice(`Read as: ${r.intents.join(", ")} -> ${r.actions.join(", ") || "no action"}`);
      refresh();
    } catch (e) {
      onNotice(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="phone">
      <label className="phone-pick">
        <span className="muted small">Phone of</span>
        <select value={selected} onChange={(e) => onSelect(Number(e.target.value))}>
          <option value={SCHEDULER}>On-call scheduler (escalations)</option>
          {caregivers?.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name} · {PERSONA_LABEL[c.persona] ?? c.persona}
              {c.id === whatsappCaregiverId ? " · WhatsApp" : ""}
            </option>
          ))}
        </select>
      </label>
      {cg && (
        <div className="muted small phone-meta">
          {cg.neighborhood} · {cg.language === "es" ? "prefers Spanish" : "English"} ·{" "}
          {cg.skills.map((s) => SKILL_LABEL[s] ?? s).join(", ")}
        </div>
      )}
      <div className="screen">
        {thread?.length === 0 && <p className="muted small center">No messages yet.</p>}
        {thread?.map((m) => (
          <div key={m.id} className={`bubble ${m.direction === "in" ? "mine" : "theirs"}`}>
            <div>{m.body}</div>
            <div className="bubble-meta">
              {fmtTime(m.sim_time)}
              {m.channel === "whatsapp" ? " · WhatsApp" : ""}
            </div>
          </div>
        ))}
      </div>
      {!isScheduler && (
        <>
          <div className="quick">
            {QUICK.map((q) => (
              <button key={q} className="chip-btn" disabled={sending} onClick={() => send(q)}>
                {q}
              </button>
            ))}
          </div>
          <form
            className="compose"
            onSubmit={(e) => {
              e.preventDefault();
              send(text);
            }}
          >
            <input
              value={text}
              maxLength={500}
              placeholder={`Text as ${cg?.name.split(" ")[0] ?? "caregiver"} (any language, typos fine)`}
              onChange={(e) => setText(e.target.value)}
            />
            <button className="primary" disabled={sending || !text.trim()}>
              Send
            </button>
          </form>
        </>
      )}
    </div>
  );
}
